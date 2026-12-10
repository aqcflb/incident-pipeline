"""
Testes para agent_shared.health — endpoint /health dos watchers.
"""
import json
import socket
import urllib.error
import urllib.request

import pytest

from agent_shared.health import iniciar_health_server


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def servidor():
    porta = _porta_livre()
    srv = iniciar_health_server(
        "test-agent",
        porta,
        lambda: {"processados_nesta_sessao": 7},
    )
    yield porta
    srv.shutdown()
    srv.server_close()


def _get(porta: int, caminho: str):
    url = f"http://127.0.0.1:{porta}{caminho}"
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_health_responde_ok(servidor):
    status, corpo = _get(servidor, "/health")
    assert status == 200
    assert corpo["status"] == "ok"
    assert corpo["agent"] == "test-agent"
    assert corpo["processados_nesta_sessao"] == 7
    assert "uptime_seconds" in corpo


def test_raiz_tambem_responde(servidor):
    status, corpo = _get(servidor, "/")
    assert status == 200
    assert corpo["status"] == "ok"


def test_rota_desconhecida_404(servidor):
    status, corpo = _get(servidor, "/nao-existe")
    assert status == 404
    assert corpo["status"] == "not_found"


def test_stats_quebradas_nao_derrubam_liveness():
    """Uma métrica com defeito não pode fazer o pod parecer morto."""
    def stats_ruins():
        raise RuntimeError("boom")

    porta = _porta_livre()
    srv = iniciar_health_server("agent-quebrado", porta, stats_ruins)
    try:
        status, corpo = _get(porta, "/health")
        assert status == 200
        assert corpo["status"] == "ok"
        assert "boom" in corpo["stats_error"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_porta_ocupada_levanta_oserror():
    with socket.socket() as s:
        s.bind(("0.0.0.0", 0))
        s.listen(1)
        ocupada = s.getsockname()[1]
        with pytest.raises(OSError):
            iniciar_health_server("x", ocupada)
