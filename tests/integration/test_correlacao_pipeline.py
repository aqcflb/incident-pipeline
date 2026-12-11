"""
Correlação de ids no pipeline completo (B-03) — atravessa pacotes, por isso
mora em tests/integration e não em shared/tests.
"""
import json

class TestCorrelacaoPontaAPonta:
    """O teste que fecha B-03: o mesmo id em todas as etapas."""

    def test_pipeline_completo_usa_um_unico_id(self, tmp_path):
        import contextlib

        from redator.main import RedatorAgent
        from triador.main import TriadorAgent
        from agent_shared.schemas import AgenteRole, RedatorConfig, TriadorConfig

        bruto = tmp_path / "bruto_1.txt"
        bruto.write_text("ERROR senha=x DAG failed scheduler")

        limpo = tmp_path / "bruto_1_limpo.txt"
        RedatorAgent(
            RedatorConfig(role=AgenteRole.REDATOR, input_path=str(bruto), output_path=str(limpo))
        ).processar(bruto, limpo)

        triador = TriadorAgent(
            TriadorConfig(
                role=AgenteRole.TRIADOR,
                input_path=str(tmp_path),
                output_path=str(tmp_path),
                log_level="CRITICAL",
            )
        )
        # Silencia o logger do triador no teste.
        with contextlib.suppress(Exception):
            triador.modelo = "keyword"
        classificacao = triador.processar(limpo)

        record = json.loads((tmp_path / "bruto_1_limpo.record.json").read_text())
        assert classificacao.limpo_id == record["pipeline_id"], (
            "classificação e record precisam do mesmo pipeline_id"
        )
        assert record["status"] == "classified"
        assert record["classificacao"] is not None
