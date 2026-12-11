"""
Correlação de ids no pipeline completo (B-03) — atravessa pacotes, por isso
mora em tests/integration e não em shared/tests.
"""
import json


class TestCorrelacaoPontaAPonta:
    """O teste que fecha B-03: o mesmo id em todas as etapas."""

    def test_pipeline_completo_usa_um_unico_id(self, tmp_path):
        import contextlib

        from agent_shared.schemas import AgenteRole, RedatorConfig, TriadorConfig
        from redator.main import RedatorAgent
        from triador.main import TriadorAgent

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

    def test_record_existe_antes_do_txt_limpo(self, tmp_path):
        """
        O consumidor (triador) herda o pipeline_id chamando ler_pipeline_id()
        no instante em que vê o .txt. Se o record só fosse gravado depois, ele
        encontraria ausente e geraria id novo — foi o bug medido no cluster.

        Aqui observamos a ordem: no momento em que o .txt aparece, o record já
        tem de estar no disco.
        """
        import os
        from unittest.mock import patch

        from agent_shared.schemas import AgenteRole, RedatorConfig
        from agent_shared.utils import caminho_record
        from redator.main import RedatorAgent

        bruto = tmp_path / "bruto_ordem.txt"
        bruto.write_text("ERROR senha=x DAG failed")
        limpo = tmp_path / "bruto_ordem_limpo.txt"

        visto: dict[str, bool] = {}
        os_replace_real = os.replace

        def replace_espiao(src, dst):
            # Dispara exatamente quando o .txt é publicado.
            if str(dst).endswith(".txt"):
                visto["record_existe"] = caminho_record(dst).exists()
            return os_replace_real(src, dst)

        with patch("redator.main.os.replace", side_effect=replace_espiao):
            RedatorAgent(
                RedatorConfig(
                    role=AgenteRole.REDATOR, input_path=str(bruto), output_path=str(limpo)
                )
            ).processar(bruto, limpo)

        assert visto.get("record_existe") is True, (
            "o .txt foi publicado antes do record; o triador geraria um id novo"
        )

    def test_conteudo_sanitizado_chega_ao_especialista_e_handoff_via_classificacao(self, tmp_path):
        """
        Regressão do fluxo real dos watchers: cada etapa passa o artefato da
        etapa anterior (*.classificacao.json) e o conteúdo sanitizado precisa
        chegar até a análise do especialista e o payload de handoff (sem segredo).
        """
        from unittest.mock import Mock

        from agent_shared.schemas import (
            AgenteRole,
            EspecialistaConfig,
            HandoffConfig,
            RedatorConfig,
            TriadorConfig,
        )
        from especialista.main import EspecialistaAgent
        from handoff.main import HandoffAgent
        from redator.main import RedatorAgent
        from triador.main import TriadorAgent

        bruto = tmp_path / "bruto_xcom.txt"
        bruto.write_text(
            "ERROR senha=SEGREDO_TESTE DAG pipeline_xcom falhou: XCom muito grande (memory error)\n",
            encoding="utf-8",
        )
        limpo = tmp_path / "bruto_xcom_limpo.txt"

        RedatorAgent(
            RedatorConfig(role=AgenteRole.REDATOR, input_path=str(bruto), output_path=str(limpo))
        ).processar(bruto, limpo)

        TriadorAgent(
            TriadorConfig(role=AgenteRole.TRIADOR, input_path=str(tmp_path), output_path=str(tmp_path))
        ).processar(limpo)

        classif_path = tmp_path / "bruto_xcom_limpo.classificacao.json"
        analise = EspecialistaAgent(
            EspecialistaConfig(
                role=AgenteRole.ESPECIALISTA,
                input_path=str(classif_path),
                output_path=str(tmp_path),
                usar_llm=False,
            )
        ).processar(classif_path)
        assert "xcom" in analise.causa_raiz.lower()

        analise_path = tmp_path / "bruto_xcom_limpo.classificacao.analise.json"
        handoff = HandoffAgent(
            HandoffConfig(
                role=AgenteRole.HANDOFF,
                input_path=str(classif_path),
                output_path=str(tmp_path),
                canais=["slack"],
            )
        )
        handoff._enviar_slack = Mock(return_value={"status": "success"})  # type: ignore[method-assign]
        handoff.processar(classif_path, analise_path)

        payload = json.loads(
            (tmp_path / "bruto_xcom_limpo.classificacao.handoff.json").read_text(encoding="utf-8")
        )
        assert "pipeline_xcom" in payload["descricao"]
        assert "SEGREDO_TESTE" not in payload["descricao"]
        assert "conteúdo não disponível" not in payload["descricao"]
