import asyncio
import json
import os
import re
import stat
import tempfile
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

import httpx2
from pydantic import TypeAdapter, ValidationError
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.providers.openai_chatgpt import (
    OpenAIChatGPTCredentialSource,
    OpenAIChatGPTCredentials,
    OpenAIChatGPTOAuthFlow,
    OpenAIChatGPTProvider,
)

PROVIDER = "openai-chatgpt"
CREDENTIALS = TypeAdapter(OpenAIChatGPTCredentials)
DEFAULT_PROFILE = "default"
PROFILE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


class ChatGPTSession(OpenAIChatGPTCredentialSource):
    """Persist one user's rotating ChatGPT grant in a private directory."""

    def __init__(self, directory: Path | None = None):
        default = Path.home() / ".local" / "state" / "whatsapp-bi" / "chatgpt"
        self.directory = directory if directory is not None else Path(
            os.getenv("BI_CHATGPT_STATE_DIR", str(default))
        ).expanduser()
        self.credentials_path = self.directory / "session.json"

    def prepare(self) -> None:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.directory.stat().st_uid != os.getuid() or self.directory.stat().st_mode & 0o077:
            raise ValueError("Use a ChatGPT session directory owned by this user with mode 0700.")

    def _write(self, path: Path, content: bytes) -> None:
        self.prepare()
        with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as temporary:
            temp_path = Path(temporary.name)
            try:
                temporary.write(content)
                temporary.flush()
                os.fsync(temporary.fileno())
                os.replace(temp_path, path)
            finally:
                temp_path.unlink(missing_ok=True)

    def host_id(self) -> str:
        self.prepare()
        path = self.directory / "host-id"
        if not path.exists():
            self._write(path, uuid4().urn.encode())
        return path.read_text().strip()

    async def load(self) -> OpenAIChatGPTCredentials:
        self.prepare()
        if not self.credentials_path.exists():
            raise FileNotFoundError("Run whatsapp-bi chatgpt-login first.")
        info = self.credentials_path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Use a ChatGPT session file owned by this user with mode 0600.")
        try:
            return CREDENTIALS.validate_json(self.credentials_path.read_bytes())
        except ValidationError:
            raise ValueError("The ChatGPT session is invalid. Sign in again or use a new state directory.") from None

    async def save(self, credentials: OpenAIChatGPTCredentials) -> None:
        self._write(self.credentials_path, json.dumps(asdict(credentials)).encode())


class ChatGPTProfiles:
    def __init__(self):
        self.root = ChatGPTSession()
        self.directory = self.root.directory / "profiles"
        self.selection = self.root.directory / "active-profile"

    def active_id(self) -> str:
        self.root.prepare()
        try:
            profile = self.selection.read_text().strip()
        except FileNotFoundError:
            return DEFAULT_PROFILE
        if not PROFILE_ID.fullmatch(profile):
            raise ValueError("The selected ChatGPT profile ID is invalid.")
        return profile

    def session(self, profile: str) -> ChatGPTSession:
        if not PROFILE_ID.fullmatch(profile):
            raise ValueError("Choose a valid ChatGPT profile ID.")
        return self.root if profile == DEFAULT_PROFILE else ChatGPTSession(self.directory / profile)

    async def _usable(self, profile: str) -> bool:
        session = self.session(profile)
        if not session.credentials_path.is_file():
            return False
        try:
            credentials = await session.load()
            return bool(credentials.access_token and credentials.refresh_token and credentials.plan_usage_granted)
        except (OSError, ValueError):
            return False

    async def status(self) -> dict:
        active = self.active_id()
        profiles = []
        if self.root.credentials_path.is_file():
            profiles.append({"id": DEFAULT_PROFILE, "label": "Original server connection", "ready": await self._usable(DEFAULT_PROFILE)})
        if self.directory.is_dir():
            for path in sorted(self.directory.iterdir()):
                if path.name == DEFAULT_PROFILE or not PROFILE_ID.fullmatch(path.name) or not path.is_dir():
                    continue
                try:
                    label = (path / "label").read_text().strip()
                except (OSError, ValueError):
                    continue
                profiles.append({"id": path.name, "label": label[:80], "ready": await self._usable(path.name)})
        mode, _, model = os.getenv("BI_MODEL", "openai:gpt-5-mini").partition(":")
        return {
            "model": model or None,
            "mode": "chatgpt" if mode == PROVIDER else "api_key",
            "active_profile": active if any(p["id"] == active for p in profiles) else None,
            "profiles": profiles,
        }

    async def activate(self, profile: str) -> None:
        if not os.getenv("BI_MODEL", "openai:gpt-5-mini").startswith(f"{PROVIDER}:"):
            raise ValueError("Select a ChatGPT plan model on the agent before switching profiles.")
        if not await self._usable(profile):
            raise ValueError("This profile needs a ChatGPT session with plan usage enabled.")
        self.root._write(self.selection, profile.encode())

    async def import_profile(self, profile: str, label: str, source: Path) -> None:
        session = self.session(profile)
        label = label.strip()
        if profile == DEFAULT_PROFILE or not 1 <= len(label) <= 80 or not label.isprintable():
            raise ValueError("Use a new profile ID and a visible label of up to 80 characters.")
        info = source.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > 65536:
            raise ValueError("Use a private session file owned by the agent user with mode 0600.")
        try:
            credentials = CREDENTIALS.validate_json(source.read_bytes())
        except ValidationError:
            raise ValueError("This is not a valid WhatsApp BI ChatGPT session.") from None
        if not credentials.plan_usage_granted or not credentials.access_token or not credentials.refresh_token:
            raise ValueError("The imported session needs ChatGPT plan usage permission.")
        self.root.prepare()
        self.directory.mkdir(mode=0o700, exist_ok=True)
        try:
            session.directory.mkdir(mode=0o700)
        except FileExistsError:
            raise ValueError("This profile ID already exists. Use a new ID for a replacement session.") from None
        await session.save(credentials)
        session._write(session.directory / "label", label.encode())


class ChatGPTTransport(httpx2.AsyncHTTPTransport):
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        # The plan route requires custom functions to be in a namespace.
        # Pydantic AI round-trips that namespace on the returned tool call.
        if request.method == "POST" and request.url == "https://api.openai.com/v1/responses":
            payload = json.loads(await request.aread())
            tools = payload.get("tools") or []
            functions = [tool for tool in tools if tool["type"] == "function"]
            if functions:
                payload["tools"] = [tool for tool in tools if tool["type"] != "function"] + [
                    {
                        "type": "namespace",
                        "name": "inventory",
                        "description": "Read verified inventory revenue.",
                        "tools": functions,
                    }
                ]
                headers = request.headers.copy()
                headers.pop("content-length", None)
                request = httpx2.Request(
                    request.method, request.url, headers=headers, json=payload,
                    extensions=request.extensions,
                )
        return await super().handle_async_request(request)


@asynccontextmanager
async def configured_model():
    selection = os.getenv("BI_MODEL", "openai:gpt-5-mini")
    prefix, _, name = selection.partition(":")
    if prefix != PROVIDER:
        yield selection
        return
    profiles = ChatGPTProfiles()
    session = profiles.session(profiles.active_id())
    if not name:
        raise ValueError("Select a model listed by whatsapp-bi chatgpt-models.")
    credentials = await session.load()
    if not credentials.plan_usage_granted:
        raise ValueError("Run whatsapp-bi chatgpt-login and approve ChatGPT plan usage.")
    async with httpx2.AsyncClient(transport=ChatGPTTransport()) as http:
        provider = OpenAIChatGPTProvider(credential_source=session, http_client=http)
        yield OpenAIResponsesModel(name, provider=provider)


async def chatgpt_login(port: int) -> None:
    session = ChatGPTSession()
    try:
        previous = await session.load()
    except FileNotFoundError:
        previous = None
    flow = OpenAIChatGPTOAuthFlow(
        app_name="WhatsApp BI",
        host_id=session.host_id(),
        client_id=previous.client_id if previous else None,
        redirect_uri=f"http://127.0.0.1:{port}/auth/callback",
    )
    params = {"prompt": "consent"} if previous and not previous.plan_usage_granted else None
    print("Open this URL on this computer and approve ChatGPT plan usage.", flush=True)
    print(flow.authorization_url(extra_params=params), flush=True)
    async with asyncio.timeout(180):
        credentials = await flow.exchange_code_from_callback()
    await session.save(credentials)
    if not credentials.plan_usage_granted:
        raise ValueError("ChatGPT sign-in completed without permission to use your plan.")
    print("ChatGPT plan connected. Run whatsapp-bi chatgpt-models to list available models.")


async def chatgpt_models() -> None:
    profiles = ChatGPTProfiles()
    async with OpenAIChatGPTProvider(credential_source=profiles.session(profiles.active_id())) as provider:
        catalog = await provider.client.get("/models", cast_to=dict)
    for model in catalog["models"]:
        if model.get("visibility") == "list":
            print(f"{PROVIDER}:{model['slug']}")
