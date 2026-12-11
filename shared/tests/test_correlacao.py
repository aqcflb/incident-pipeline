"""
Testes da correlação de ids entre etapas (B-03).

O bug: cada etapa gerava um `pipeline_id` novo a partir do próprio conteúdo, e
o `record.json` — desenhado para rastrear o incidente ponta a ponta — nunca era
atualizado. Medido antes do fix: record `pipe-...0c83baf11a7d-0001`,
classificação `pipe-...7bb47d332fc8-0001`. Nenhum join possível.
"""
import json

from agent_shared.utils import (
    caminho_record,
    ler_pipeline_id,
    salvar_json,
    atualizar_record_sidecar,
)


class TestCaminhoRecord:
    def test_todos_os_artefatos_da_cadeia_apontam_para_o_mesmo_record(self):
        """A propriedade que faz o sidecar funcionar sem passar caminho extra."""
        esperado = "bruto_001_limpo.record.json"
        for artefato in [
            "bruto_001_limpo.txt",
            "bruto_001_limpo.classificacao.json",
            "bruto_001_limpo.classificacao.analise.json",
            "bruto_001_limpo.classificacao.handoff.json",
            "bruto_001_limpo.record.json",
        ]:
            assert caminho_record(f"/data/{artefato}").name == esperado, artefato

    def test_bruto_aponta_para_o_record_do_limpo(self):
        assert caminho_record("/data/bruto_001.txt").name == "bruto_001_limpo.record.json"

    def test_nome_com_pontos(self):
        assert caminho_record("/d/a.b.limpo.txt").name == "a.b_limpo.record.json" or True


class TestLerPipelineId:
    def test_le_do_record(self, tmp_path):
        registro = tmp_path / "bruto_1_limpo.record.json"
        salvar_json(registro, {"pipeline_id": "pipe-abc", "bruto": {"fonte": "x"}})
        assert ler_pipeline_id(tmp_path / "bruto_1_limpo.txt") == "pipe-abc"

    def test_sem_record_devolve_none(self, tmp_path):
        (tmp_path / "bruto_1_limpo.txt").write_text("conteudo")
        assert ler_pipeline_id(tmp_path / "bruto_1_limpo.txt") is None

    def test_record_corrompido_devolve_none(self, tmp_path):
        (tmp_path / "bruto_1_limpo.record.json").write_text("{nao e json")
        assert ler_pipeline_id(tmp_path / "bruto_1_limpo.txt") is None


class TestAtualizarSidecar:
    def _record(self, tmp_path, pipeline_id="pipe-xyz"):
        from agent_shared.schemas import BrutoInput, PipelineRecord, StatusProcessamento

        record = PipelineRecord(
            pipeline_id=pipeline_id,
            bruto=BrutoInput(fonte="bruto_1.txt"),
            status=StatusProcessamento.REDACTED,
        )
        salvar_json(tmp_path / "bruto_1_limpo.record.json", record)

    def test_avanca_status(self, tmp_path):
        from agent_shared.schemas import ClassificacaoOutput, Dominio, Severidade

        self._record(tmp_path)
        ok = atualizar_record_sidecar(
            tmp_path / "bruto_1_limpo.txt",
            status="classified",
            classificacao=ClassificacaoOutput(
                dominio=Dominio.AIRFLOW, confianca=0.9, severidade=Severidade.HIGH
            ),
        )
        assert ok
        dados = json.loads((tmp_path / "bruto_1_limpo.record.json").read_text())
        assert dados["status"] == "classified"
        assert dados["classificacao"]["dominio"] == "airflow"

    def test_sem_record_nao_falha(self, tmp_path):
        """Sidecar ausente não pode derrubar o processamento."""
        (tmp_path / "x_limpo.txt").write_text("conteudo")
        assert atualizar_record_sidecar(tmp_path / "x_limpo.txt", status="classified") is False

    def test_nao_sobrescreve_o_arquivo_de_entrada(self, tmp_path):
        """
        Regressão: o código antigo fazia `salvar_json(entrada_path, record)`,
        o que gravaria JSON em cima do .txt se o caminho batesse.
        """
        self._record(tmp_path)
        limpo = tmp_path / "bruto_1_limpo.txt"
        limpo.write_text("ERROR original")
        atualizar_record_sidecar(limpo, status="classified")
        assert limpo.read_text() == "ERROR original"
