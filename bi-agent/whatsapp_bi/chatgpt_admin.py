import hmac
import os

from pydantic import BaseModel, Field, ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse

from .chatgpt import ChatGPTProfiles


class ProfileSelection(BaseModel):
    profile_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")


async def chatgpt_connection(request: Request) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    expected = os.getenv("BI_CONNECTION_ADMIN_TOKEN", "")
    if not expected:
        return JSONResponse({"detail": "Connection management is disabled."}, status_code=404, headers=headers)
    if not hmac.compare_digest(f"Bearer {expected}".encode(), request.headers.get("Authorization", "").encode()):
        return JSONResponse({"detail": "Unauthorized."}, status_code=403, headers=headers)
    profiles = ChatGPTProfiles()
    try:
        if request.method == "POST":
            try:
                choice = ProfileSelection.model_validate_json(await request.body())
            except ValidationError:
                return JSONResponse({"detail": "Choose a valid profile."}, status_code=400, headers=headers)
            try:
                await profiles.activate(choice.profile_id)
            except ValueError as error:
                return JSONResponse({"detail": str(error)}, status_code=400, headers=headers)
        return JSONResponse(await profiles.status(), headers=headers)
    except (OSError, ValueError):
        return JSONResponse({"detail": "The private connection store could not be read."}, status_code=503, headers=headers)
