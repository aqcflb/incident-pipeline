"""
Helper HTTP para webhooks com seleção opcional de família IP (`HTTP_IP_FAMILY`).

Em redes corporativas onde o DNS devolve registros AAAA sem rota IPv6 funcional,
`requests.post` pode pendurar até o timeout tentando IPv6 primeiro. Definir
`HTTP_IP_FAMILY=4` força `AF_INET` sem exigir alterações no sistema operacional.
"""
import os
import socket
import threading
from typing import Any

import requests

_GAI_LOCK = threading.Lock()


def post_webhook(
    url: str,
    json_body: dict[str, Any],
    timeout: int = 10,
    ip_family: str | None = None,
) -> requests.Response:
    """Envia POST JSON respeitando `HTTP_IP_FAMILY` (`auto` | `4` | `6`)."""
    familia = (ip_family if ip_family is not None else os.getenv("HTTP_IP_FAMILY", "auto")).strip().lower()
    if familia not in ("4", "6"):
        return requests.post(url, json=json_body, timeout=timeout)

    alvo = socket.AF_INET if familia == "4" else socket.AF_INET6
    import urllib3.util.connection as urllib3_cn

    with _GAI_LOCK:
        original = urllib3_cn.allowed_gai_family
        urllib3_cn.allowed_gai_family = lambda: alvo
        try:
            return requests.post(url, json=json_body, timeout=timeout)
        finally:
            urllib3_cn.allowed_gai_family = original
