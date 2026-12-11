"""
Testes do `settle` (B-02): não processar arquivo que ainda está sendo escrito.

O bug original: o redator truncava e começava a escrever `bruto_001_limpo.txt`;
a varredura do triador pegava o arquivo com 300 KB de 2 MB, hasheava o parcial
e classificava. Pior: o prefixo podia ainda conter segredo não redatado.
"""
import time
from pathlib import Path

import pytest

from agent_shared.state import EstadoProcessados
from agent_shared.watcher import Assinatura, Varredura


def _varredura(tmp_path, processar, **kw):
    kw.setdefault("estado", EstadoProcessados(tmp_path / "state.json"))
    return Varredura("t", tmp_path, "*.txt", processar, **kw)


class TestAssinatura:
    def test_muda_quando_o_conteudo_cresce(self, tmp_path):
        f = tmp_path / "a.txt"
        f.write_text("a")
        antes = Assinatura.de(f)
        f.write_text("abc")
        depois = Assinatura.de(f)
        assert antes != depois

    def test_estavel_sem_mudanca(self, tmp_path):
        f = tmp_path / "a.txt"
        f.write_text("abc")
        assert Assinatura.de(f) == Assinatura.de(f)


class TestSettle:
    def test_settle_zero_desliga_e_processa_imediatamente(self, tmp_path):
        chamadas = []
        v = _varredura(tmp_path, chamadas.append, settle_segundos=0)
        (tmp_path / "a.txt").write_text("conteudo")
        assert v.executar() == 1
        assert len(chamadas) == 1

    def test_arquivo_estavel_e_processado_apos_a_janela(self, tmp_path):
        chamadas = []
        v = _varredura(tmp_path, chamadas.append, settle_segundos=0.2)
        (tmp_path / "a.txt").write_text("conteudo")

        assert v.executar() == 0, "primeira varredura só registra a assinatura"
        time.sleep(0.25)
        assert v.executar() == 1
        assert len(chamadas) == 1

    def test_arquivo_ainda_escrevendo_nao_e_processado(self, tmp_path):
        """
        O cenário do bug: o arquivo cresce entre varreduras. Nenhuma delas
        deve processar, porque o conteúdo visto não é o final.
        """
        chamadas = []
        v = _varredura(tmp_path, chamadas.append, settle_segundos=0.2)
        alvo = tmp_path / "a.txt"
        alvo.write_text("parte 1")

        for _ in range(3):
            time.sleep(0.12)  # < settle
            with alvo.open("a") as f:
                f.write(" parte 2")
            v.executar()

        assert chamadas == [], "processou arquivo em escrita"

        # Quando o produtor para, o arquivo é processado (uma vez só).
        time.sleep(0.3)
        assert v.executar() == 1
        assert len(chamadas) == 1

    def test_conteudo_do_processamento_e_o_final(self, tmp_path):
        """A prova que importa: o agente leu o texto COMPLETO."""
        lidos = []
        v = _varredura(tmp_path, lambda p: lidos.append(p.read_text()),
                       settle_segundos=0.15)
        alvo = tmp_path / "a.txt"
        alvo.write_text("inicio ")
        v.executar()          # registra
        time.sleep(0.08)
        alvo.write_text("inicio senha=SEGREDO fim")  # ainda mudando
        v.executar()          # reinicia contagem
        time.sleep(0.2)
        v.executar()          # agora estável

        assert lidos == ["inicio senha=SEGREDO fim"]

    def test_settle_nao_impede_reprocessar_conteudo_novo(self, tmp_path):
        chamadas = []
        v = _varredura(tmp_path, lambda p: chamadas.append(p.read_text()),
                       settle_segundos=0.1)
        alvo = tmp_path / "a.txt"
        alvo.write_text("v1")
        v.executar()            # 1ª: registra assinatura
        time.sleep(0.15)
        v.executar()            # 2ª: estável -> processa v1
        alvo.write_text("v2")   # conteúdo novo = trabalho novo
        v.executar()            # registra a mudança
        time.sleep(0.15)
        v.executar()
        assert chamadas == ["v1", "v2"]


class TestSettleEIdempotencia:
    def test_settle_nao_atrapalha_marcar_como_processado(self, tmp_path):
        v = _varredura(tmp_path, lambda p: None, settle_segundos=0.1)
        (tmp_path / "a.txt").write_text("x")
        v.executar()            # registra a primeira assinatura
        time.sleep(0.15)
        assert v.executar() == 1
        assert len(v.estado) == 1
        time.sleep(0.15)
        assert v.executar() == 0, "não pode reprocessar depois do settle"

    def test_diretorio_grande_nao_acumula_vistos(self, tmp_path):
        v = _varredura(tmp_path, lambda p: None, settle_segundos=0.1)
        for i in range(50):
            (tmp_path / f"f{i}.txt").write_text(str(i))
        v.executar()
        # limpeza só dispara acima de 2000, mas as chaves precisam existir agora
        assert len(v._vistos) == 50
