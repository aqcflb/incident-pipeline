"""
Testes para /metrics Prometheus (B-10), timestamps UTC aware (B-07) e
compatibilidade `ambiguo` / `ambíguo` (B-06).
"""
import socket
import urllib.request
from datetime import UTC

from agent_shared.health import iniciar_health_server
from agent_shared.schemas import BrutoInput, ClassificacaoOutput, Dominio, PipelineRecord


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestMetricsEndpoint:
    """Valida exposição Prometheus em GET /metrics (B-10)."""

    def test_metrics_expoe_contadores_e_gauges_do_watcher(self):
        porta = _porta_livre()
        srv = iniciar_health_server(
            "triador",
            porta,
            lambda: {
                "processados_nesta_sessao": 12,
                "falhas_nesta_sessao": 2,
                "em_espera_de_retry": 1,
                "arquivos_conhecidos": 40,
            },
        )
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{porta}/metrics", timeout=5) as r:
                assert r.status == 200
                assert "text/plain" in r.headers.get("Content-Type", "")
                corpo = r.read().decode("utf-8")

            assert 'agent_pipeline_processed_total{agent="triador"} 12' in corpo
            assert 'agent_pipeline_failures_total{agent="triador"} 2' in corpo
            assert 'agent_pipeline_retry_pending{agent="triador"} 1' in corpo
            assert 'agent_pipeline_known_files{agent="triador"} 40' in corpo
            assert 'agent_uptime_seconds{agent="triador"}' in corpo
        finally:
            srv.shutdown()
            srv.server_close()


class TestContratoUtcEAmbiguo:
    """Valida B-07 (UTC aware) e B-06 (alias ambiguo retrocompatível)."""

    def test_timestamps_sao_utc_aware(self):
        record = PipelineRecord(
            pipeline_id="pipe-utc-1",
            bruto=BrutoInput(fonte="teste.txt"),
        )
        assert record.criado_em.tzinfo == UTC
        assert record.atualizado_em.tzinfo == UTC
        assert record.bruto.timestamp_captura.tzinfo == UTC

    def test_classificacao_aceita_ambiguo_ascii_e_legado_acentuado(self):
        c_ascii = ClassificacaoOutput.model_validate(
            {"dominio": "airflow", "confianca": 0.4, "ambiguo": True}
        )
        c_legado = ClassificacaoOutput.model_validate(
            {"dominio": "airflow", "confianca": 0.4, "ambíguo": True}
        )

        assert c_ascii.ambiguo is True
        assert c_ascii.ambíguo is True
        assert c_legado.ambiguo is True
        assert c_legado.ambíguo is True

        c_ascii.ambiguo = False
        assert c_ascii.ambíguo is False

        # Round-trip de JSON com campo legado continua válido
        c_direto = ClassificacaoOutput(dominio=Dominio.HADOOP, confianca=0.9, ambíguo=False)
        recarregado = ClassificacaoOutput.model_validate(c_direto.model_dump(mode="json"))
        assert recarregado.ambiguo is False
