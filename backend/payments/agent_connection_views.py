from urllib.parse import urlsplit

import requests
from django.conf import settings
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.response import Response
from rest_framework_simplejwt.authentication import JWTAuthentication

from payments.permissions import IsAdmin


class ProfileSelectionSerializer(serializers.Serializer):
    profile_id = serializers.RegexField(r"^[a-z0-9][a-z0-9-]{0,31}$")


class ChatGPTProfileSerializer(serializers.Serializer):
    id = serializers.RegexField(r"^[a-z0-9][a-z0-9-]{0,31}$")
    label = serializers.CharField(max_length=80)
    ready = serializers.BooleanField()


class ChatGPTConnectionSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=("chatgpt", "api_key"))
    model = serializers.CharField(allow_null=True)
    active_profile = serializers.RegexField(r"^[a-z0-9][a-z0-9-]{0,31}$", allow_null=True)
    profiles = ChatGPTProfileSerializer(many=True)


@api_view(["GET", "POST"])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAdmin])
def chatgpt_connection(request):
    headers = {"Cache-Control": "no-store"}
    origin = settings.BI_CONNECTION_ADMIN_URL.rstrip("/")
    token = settings.BI_CONNECTION_ADMIN_TOKEN
    if not origin or not token:
        return Response({"configured": False}, status=503 if request.method == "POST" else 200, headers=headers)
    try:
        url = urlsplit(origin)
        if (
            url.scheme != "https" or not url.hostname or url.username or url.password
            or url.query or url.fragment or url.path
        ):
            raise ValueError
    except ValueError:
        return Response({"detail": "The agent management URL is invalid."}, status=503, headers=headers)
    payload = None
    if request.method == "POST":
        selection = ProfileSelectionSerializer(data=request.data)
        selection.is_valid(raise_exception=True)
        payload = selection.validated_data
    try:
        upstream = requests.request(
            request.method, origin + "/admin/chatgpt-connection/",
            json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=8, allow_redirects=False,
        )
        if upstream.status_code == 400:
            return Response({"detail": "This connection cannot be activated. Check its plan permission."}, status=400, headers=headers)
        upstream.raise_for_status()
        state = ChatGPTConnectionSerializer(data=upstream.json())
        if upstream.status_code != 200 or not state.is_valid():
            raise ValueError
    except (requests.RequestException, ValueError):
        return Response({"detail": "Could not reach the WhatsApp agent's connection settings."}, status=503, headers=headers)
    return Response({"configured": True, **state.validated_data}, headers=headers)
