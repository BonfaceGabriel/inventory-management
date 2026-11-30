import json
from pathlib import Path

from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from whatsapp_bi.chatgpt import ChatGPTProfiles, configured_model
from whatsapp_bi.chatgpt_admin import chatgpt_connection


def session_file(path: Path, account: str, *, allowed=True) -> Path:
    path.touch(mode=0o600)
    path.write_text(json.dumps({
        "client_id": f"test-{account}", "access_token": f"access-{account}",
        "refresh_token": f"refresh-{account}", "scope": "chatgpt.tokens.use.direct" if allowed else "",
    }))
    return path


async def test_connection_requires_service_token_and_switches_without_exposing_tokens(tmp_path, monkeypatch):
    monkeypatch.setenv("BI_CHATGPT_STATE_DIR", str(tmp_path / "private"))
    monkeypatch.setenv("BI_MODEL", "openai-chatgpt:gpt-test")
    monkeypatch.setenv("BI_CONNECTION_ADMIN_TOKEN", "test-bridge")
    profiles = ChatGPTProfiles()
    profiles.root.prepare()
    session_file(profiles.root.credentials_path, "original")
    await profiles.import_profile("second", "Second account", session_file(tmp_path / "import.json", "second"))
    app = Starlette(routes=[Route("/admin/chatgpt-connection/", chatgpt_connection, methods=["GET", "POST"])])
    path = "/admin/chatgpt-connection/"
    headers = {"Authorization": "Bearer test-bridge"}
    with TestClient(app) as client:
        assert client.get(path).status_code == 403
        assert client.post(path, headers=headers, json={"profile_id": "../private"}).status_code == 400
        before = client.get(path, headers=headers)
        assert before.json()["active_profile"] == "default"
        response = client.post(path, headers=headers, json={"profile_id": "second"})
        assert response.status_code == 200
        assert response.json()["active_profile"] == "second"
        assert response.headers["Cache-Control"] == "no-store"
        assert "access-second" not in response.text
        assert "refresh-second" not in response.text
    assert (await profiles.root.load()).client_id == "test-original"
    assert (await profiles.session(profiles.active_id()).load()).client_id == "test-second"

    # Starting a new provider instance reads the selected session from disk.
    selected = []
    original_load = type(profiles.root).load

    async def capture(self):
        credentials = await original_load(self)
        selected.append(credentials.client_id)
        return credentials

    monkeypatch.setattr(type(profiles.root), "load", capture)
    async with configured_model():
        pass
    assert selected == ["test-second"]
