"""
Testes de regressão dos bugs encontrados na auditoria de corretude.

Mora em tests/integration, e não em shared/tests, porque atravessa pacotes:
importa redator e handoff para provar que o Redator não vaza segredo no record
e que o Handoff não silencia falha de entrega. shared/tests deve continuar
importável só com a lib shared instalada (é o que o job test-shared faz).

Cada teste aqui falha no código anterior e passa no atual.
"""
import json
import threading
import time
from pathlib import Path

import pytest

from agent_shared.schemas import AgenteRole, BrutoInput, HandoffConfig, PipelineRecord
from agent_shared.state import EstadoProcessados
from agent_shared.utils import carregar_json, salvar_json


class TestSegredoNaoVazaParaORecord:
    """
    O record.json é gravado no PVC compartilhado. Guardar o bruto ali anula a
    redação: o segredo que o Redator removeu do .txt continua legível.
    """

    def test_record_nao_contem_bruto_original(self, tmp_path):
        from redator.main import RedatorAgent
        from agent_shared.schemas import RedatorConfig

        entrada = tmp_path / "bruto.txt"
        saida = tmp_path / "limpo.txt"
        entrada.write_text("ERROR senha=SENHA_SECRETA token=TOKEN_SECRETO\n")

        agente = RedatorAgent(
            RedatorConfig(role=AgenteRole.REDATOR, input_path=str(entrada), output_path=str(saida))
        )
        agente.processar(entrada, saida)

        record_txt = (tmp_path / "limpo.record.json").read_text(encoding="utf-8")
        assert "SENHA_SECRETA" not in record_txt
        assert "TOKEN_SECRETO" not in record_txt

        # E o .txt limpo também está redatado (sanidade do caminho principal).
        assert "SENHA_SECRETA" not in saida.read_text(encoding="utf-8")

    def test_record_guarda_referencia_ao_bruto(self, tmp_path):
        from redator.main import RedatorAgent
        from agent_shared.schemas import RedatorConfig

        entrada = tmp_path / "bruto.txt"
        saida = tmp_path / "limpo.txt"
        entrada.write_text("ERROR senha=x\n")

        RedatorAgent(
            RedatorConfig(role=AgenteRole.REDATOR, input_path=str(entrada), output_path=str(saida))
        ).processar(entrada, saida)

        record = carregar_json(tmp_path / "limpo.record.json", PipelineRecord)
        assert record.bruto.conteudo is None
        assert record.bruto.metadata["bruto_ref"] == str(entrada)

    def test_schema_aceita_record_sem_bruto(self):
        """Contrato: o bruto é opcional (não persistido por padrão)."""
        record = PipelineRecord(
            pipeline_id="p1",
            bruto=BrutoInput(fonte="bruto.txt"),
        )
        assert record.bruto.conteudo is None


class TestHandoffNaoSilencia:
    """
    Sem isso, um incidente cujo envio falhou era marcado como processado e
    nunca mais tentado: o ticket simplesmente não existia e ninguém sabia.
    """

    def _classificacao(self, tmp_path):
        p = tmp_path / "a.classificacao.json"
        p.write_text(json.dumps({
            "dominio": "airflow", "severidade": "high", "confianca": 0.9,
            "tags": [], "ambíguo": False, "limpo_id": "x",
        }))
        return p

    def test_nenhum_canal_entregue_levanta(self, tmp_path):
        from handoff.main import HandoffAgent, HandoffNaoEntregue

        agente = HandoffAgent(HandoffConfig(
            role=AgenteRole.HANDOFF, input_path=str(tmp_path),
            output_path=str(tmp_path), canais=["slack"], slack_webhook_url="",
        ))
        with pytest.raises(HandoffNaoEntregue):
            agente.processar(self._classificacao(tmp_path), None)

    def test_watcher_nao_marca_quando_handoff_falha(self, tmp_path):
        """A chave não pode ser gravada: o arquivo precisa ser retentado."""
        from handoff.main import HandoffAgent
        from agent_shared.watcher import Varredura

        self._classificacao(tmp_path)
        agente = HandoffAgent(HandoffConfig(
            role=AgenteRole.HANDOFF, input_path=str(tmp_path),
            output_path=str(tmp_path), canais=["slack"], slack_webhook_url="",
        ))
        estado = EstadoProcessados(tmp_path / "state.json")
        # settle_segundos=0: aqui o alvo é o comportamento de falha, não o
        # settle (que é coberto em shared/tests/test_settle.py).
        v = Varredura("handoff", tmp_path, "*.classificacao.json",
                      lambda p: agente.processar(p, None), estado, settle_segundos=0)

        assert v.executar() == 0
        assert len(estado) == 0, "nada entregue não pode virar 'processado'"
        assert v.falhas_sessao == 1
        assert v.stats()["em_espera_de_retry"] == 1


class TestEscritaAtomica:
    """Leitor concorrente não pode ver JSON pela metade."""

    def test_salvar_json_concorrente_sem_truncamento(self, tmp_path):
        dados = {"dominio": "airflow", "tags": ["x"] * 5000}
        alvo = tmp_path / "c.json"
        erros = []
        parar = threading.Event()

        def escritor():
            for _ in range(30):
                salvar_json(alvo, dados)
            parar.set()

        def leitor():
            while not parar.is_set():
                try:
                    json.loads(alvo.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    erros.append("truncado")
                except FileNotFoundError:
                    pass

        t1 = threading.Thread(target=escritor)
        t2 = threading.Thread(target=leitor)
        t1.start(); t2.start()
        t1.join(); t2.join()

        assert erros == [], f"{len(erros)} leituras de JSON truncado"
        assert list(tmp_path.glob("*.tmp")) == [], "arquivo temporário órfão"

    def test_redator_grava_txt_atomicamente(self, tmp_path):
        """O triador faz glob no mesmo diretório; o nome final só aparece pronto."""
        from redator.main import RedatorAgent
        from agent_shared.schemas import RedatorConfig

        entrada = tmp_path / "bruto.txt"
        entrada.write_text("ERROR senha=x\n")
        saida = tmp_path / "limpo.txt"

        RedatorAgent(
            RedatorConfig(role=AgenteRole.REDATOR, input_path=str(entrada), output_path=str(saida))
        ).processar(entrada, saida)

        assert saida.exists()
        assert list(tmp_path.glob("*.tmp")) == []

    def test_redator_cria_diretorio_de_saida(self, tmp_path):
        """Em k8s o mountPath /data esconde o /data/out criado no Dockerfile."""
        from redator.main import RedatorAgent
        from agent_shared.schemas import RedatorConfig

        entrada = tmp_path / "bruto.txt"
        entrada.write_text("ERROR senha=x\n")
        saida = tmp_path / "nao" / "existe" / "limpo.txt"

        RedatorAgent(
            RedatorConfig(role=AgenteRole.REDATOR, input_path=str(entrada), output_path=str(saida))
        ).processar(entrada, saida)

        assert saida.exists()


class TestEstadoComMultiplosProcessos:
    """Duas réplicas no mesmo PVC não podem apagar as chaves uma da outra."""

    def test_merge_preserva_chaves_de_outro_processo(self, tmp_path):
        caminho = tmp_path / "s.json"
        a = EstadoProcessados(caminho)
        b = EstadoProcessados(caminho)

        a.marcar("arqA")
        b.marcar("arqB")

        final = EstadoProcessados(caminho)
        assert final.ja_processado("arqA")
        assert final.ja_processado("arqB")
        assert len(final) == 2

    def test_poda_remove_os_mais_antigos_por_timestamp(self, tmp_path):
        caminho = tmp_path / "s.json"
        caminho.write_text(json.dumps({"versao": 1, "chaves": {
            "recente|h": "2026-01-01T00:00:00+00:00",
            "antigo|h": "2020-01-01T00:00:00+00:00",
        }}))
        estado = EstadoProcessados(caminho, max_entradas=1)
        estado.marcar("outro|h")

        final = EstadoProcessados(caminho)
        # a recém-marcada é sempre preservada
        assert final.ja_processado("outro|h")
        # e a poda remove a mais antiga por timestamp, não a primeira do dict
        assert not final.ja_processado("antigo|h")


class TestFiltroQuebradoNaoSomeComOArquivo:
    """JSON truncado no filtro deixava o incidente pulado para sempre."""

    def test_filtro_com_excecao_conta_falha_e_retenta(self, tmp_path):
        from agent_shared.watcher import Varredura

        (tmp_path / "a.classificacao.json").write_text("{truncado")

        def filtro(p):
            return json.loads(p.read_text()) is not None

        estado = EstadoProcessados(tmp_path / "s.json")
        v = Varredura("x", tmp_path, "*.classificacao.json",
                      lambda p: None, estado, deve_processar=filtro)

        assert v.executar() == 0
        assert v.falhas_sessao == 1
        assert v.stats()["em_espera_de_retry"] == 1
        assert len(estado) == 0
