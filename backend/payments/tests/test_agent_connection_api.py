from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APISimpleTestCase


@override_settings(BI_CONNECTION_ADMIN_URL="https://agent.example", BI_CONNECTION_ADMIN_TOKEN="test-bridge-key")
class AgentConnectionAPITest(APISimpleTestCase):
    def setUp(self):
        self.url = reverse("chatgpt-connection")

    @patch("payments.agent_connection_views.requests.request")
    def test_requires_inventory_admin(self, remote):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.client.force_authenticate(user=SimpleNamespace(is_authenticated=True, role="PROCESSOR", pk=1))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        remote.assert_not_called()

    @patch("payments.agent_connection_views.requests.request")
    def test_proxies_selection_and_only_returns_public_status_fields(self, remote):
        self.client.force_authenticate(user=SimpleNamespace(is_authenticated=True, role="ADMIN", pk=2))
        remote.return_value = Mock(status_code=200)
        remote.return_value.json.return_value = {
            "mode": "chatgpt", "model": "gpt-test", "active_profile": "second",
            "profiles": [{"id": "second", "label": "Second account", "ready": True, "access_token": "private"}],
            "refresh_token": "private",
        }
        self.assertEqual(self.client.post(self.url, {"profile_id": "../invalid"}, format="json").status_code, 400)
        remote.assert_not_called()
        response = self.client.post(self.url, {"profile_id": "second"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response.json()["profiles"], [{"id": "second", "label": "Second account", "ready": True}])
        self.assertNotIn("refresh_token", response.json())
        remote.assert_called_once_with(
            "POST", "https://agent.example/admin/chatgpt-connection/", json={"profile_id": "second"},
            headers={"Authorization": "Bearer test-bridge-key"}, timeout=8, allow_redirects=False,
        )
