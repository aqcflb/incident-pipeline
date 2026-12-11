"""
Testes do helper HTTP com controle de família IP (HTTP_IP_FAMILY).
"""
import socket
from unittest.mock import Mock, patch

import urllib3.util.connection as urllib3_cn

from handoff.http_client import post_webhook


class TestHttpClient:
    """Garante seleção opcional de IPv4/IPv6 e restauração segura do estado global."""

    def test_auto_chama_requests_post_direto(self, monkeypatch):
        monkeypatch.delenv("HTTP_IP_FAMILY", raising=False)
        with patch("requests.post", return_value=Mock(status_code=200)) as mock_post:
            resp = post_webhook("https://chat.example/hook", {"ok": True}, timeout=5)
        assert resp.status_code == 200
        mock_post.assert_called_once_with("https://chat.example/hook", json={"ok": True}, timeout=5)

    def test_ipv4_forca_af_inet_e_restaura_depois(self):
        original = urllib3_cn.allowed_gai_family
        familia_vista: list[socket.AddressFamily] = []

        def fake_post(url: str, json: dict, timeout: int) -> Mock:
            familia_vista.append(urllib3_cn.allowed_gai_family())
            return Mock(status_code=200)

        with patch("requests.post", side_effect=fake_post):
            resp = post_webhook("https://chat.example/hook", {"a": 1}, timeout=5, ip_family="4")

        assert resp.status_code == 200
        assert familia_vista == [socket.AF_INET]
        assert urllib3_cn.allowed_gai_family is original
