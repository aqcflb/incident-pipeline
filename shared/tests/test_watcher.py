"""
Testes para agent_shared.watcher — a varredura dos watchers da Fase 1.

Cobrem o que o laço antigo (set em memória) não fazia: sobreviver a restart,
adiar sem marcar, e não martelar um arquivo que falha.
"""
import logging

import pytest

from agent_shared.state import EstadoProcessados
from agent_shared.watcher import Varredura


@pytest.fixture
def log_silencioso():
    log = logging.getLogger("test-watcher")
    log.setLevel(logging.CRITICAL)
    return log


def _varredura(tmp_path, processar, **kwargs):
    entrada = tmp_path / "in"
    entrada.mkdir(exist_ok=True)
    kwargs.setdefault("estado", EstadoProcessados(tmp_path / "estado.json"))
    kwargs.setdefault("settle_segundos", 0)
    return Varredura(
        agent_name="test",
        diretorio=entrada,
        padrao="*.txt",
        processar=processar,
        logger=kwargs.pop("logger", logging.getLogger("test-watcher")),
        **kwargs,
    ), entrada


class TestVarreduraBasica:
    def test_processa_uma_vez(self, tmp_path, log_silencioso):
        chamadas = []

        def processar(p):
            chamadas.append(p.name)

        v, entrada = _varredura(tmp_path, processar, logger=log_silencioso)
        (entrada / "a.txt").write_text("1")

        assert v.executar() == 1
        assert v.executar() == 0, "na mesma sessão o arquivo não deve ser reprocessado"
        assert chamadas == ["a.txt"]

    def test_restart_nao_reprocessa(self, tmp_path, log_silencioso):
        """O caso real: pod reiniciou e o PVC manteve os arquivos."""
        chamadas = []

        def processar(p):
            chamadas.append(p.name)

        estado_path = tmp_path / "estado.json"
        v1, entrada = _varredura(
            tmp_path, processar,
            estado=EstadoProcessados(estado_path), logger=log_silencioso,
        )
        (entrada / "a.txt").write_text("1")
        v1.executar()

        v2 = Varredura(
            agent_name="test",
            diretorio=entrada,
            padrao="*.txt",
            processar=processar,
            estado=EstadoProcessados(estado_path),  # novo processo, mesmo disco
            logger=log_silencioso,
            settle_segundos=0,
        )
        assert v2.executar() == 0
        assert chamadas == ["a.txt"]

    def test_conteudo_novo_no_mesmo_nome_reprocessa(self, tmp_path, log_silencioso):
        chamadas = []

        def processar(p):
            chamadas.append(p.read_text())

        v, entrada = _varredura(tmp_path, processar, logger=log_silencioso)
        arq = entrada / "a.txt"
        arq.write_text("v1")
        v.executar()
        arq.write_text("v2")
        assert v.executar() == 1
        assert chamadas == ["v1", "v2"]

    def test_ignora_diretorios(self, tmp_path, log_silencioso):
        v, entrada = _varredura(tmp_path, lambda p: None, logger=log_silencioso)
        (entrada / "dir.txt").mkdir()
        assert v.executar() == 0


class TestFiltro:
    def test_deve_processar_false_adia_sem_marcar(self, tmp_path, log_silencioso):
        """Arquivo ambíguo sem análise ainda: não é processado nem marcado."""
        pronto = {"ok": False}

        def processar(p):
            raise AssertionError("nao deveria processar")

        v, entrada = _varredura(
            tmp_path, processar,
            deve_processar=lambda p: pronto["ok"],
            logger=log_silencioso,
        )
        (entrada / "a.txt").write_text("1")

        assert v.executar() == 0
        pronto["ok"] = True
        v.processar = lambda p: None
        assert v.executar() == 1

    def test_filtro_que_falha_nao_mata_varredura(self, tmp_path, log_silencioso):
        processados = []

        def filtro(p):
            raise ValueError("json invalido")

        v, entrada = _varredura(
            tmp_path, processados.append,
            deve_processar=filtro, logger=log_silencioso,
        )
        (entrada / "a.txt").write_text("1")
        assert v.executar() == 0
        assert processados == []


class TestFalhas:
    def test_falha_nao_marca_e_entra_em_backoff(self, tmp_path, log_silencioso):
        tentativas = []

        def processar(p):
            tentativas.append(1)
            raise RuntimeError("boom")

        v, entrada = _varredura(tmp_path, processar, logger=log_silencioso)
        (entrada / "a.txt").write_text("1")

        assert v.executar() == 0
        assert len(tentativas) == 1
        # segunda varredura imediata: ainda em backoff, não tenta de novo
        assert v.executar() == 0
        assert len(tentativas) == 1
        assert v.falhas_sessao == 1
        assert v.stats()["em_espera_de_retry"] == 1

    def test_sucesso_apos_falha_e_marcado(self, tmp_path, log_silencioso):
        chamadas = []

        def processar(p):
            chamadas.append(1)
            if len(chamadas) == 1:
                raise RuntimeError("boom")

        v, entrada = _varredura(tmp_path, processar, logger=log_silencioso)
        (entrada / "a.txt").write_text("1")
        v.executar()

        # simula passagem do tempo: libera o backoff sem dormir
        v._aguardar_ate.clear()
        assert v.executar() == 1
        assert len(v.estado) == 1

    def test_erro_no_glob_nao_propaga(self, tmp_path, log_silencioso):
        v, _ = _varredura(tmp_path, lambda p: None, logger=log_silencioso)
        v.diretorio = tmp_path / "nao-existe-e-nao-cria"
        assert v.executar() == 0


class TestStats:
    def test_contadores(self, tmp_path, log_silencioso):
        v, entrada = _varredura(tmp_path, lambda p: None, logger=log_silencioso)
        (entrada / "a.txt").write_text("1")
        (entrada / "b.txt").write_text("2")
        v.executar()

        s = v.stats()
        assert s["processados_nesta_sessao"] == 2
        assert s["arquivos_conhecidos"] == 2
        assert s["falhas_nesta_sessao"] == 0
        assert s["ultimo_processamento"] is not None
