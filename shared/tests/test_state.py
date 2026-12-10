"""
Testes para agent_shared.state — idempotência persistente dos watchers.
"""
from pathlib import Path

from agent_shared.state import EstadoProcessados, chave_arquivo, hash_conteudo


class TestHashEChave:
    """Hash de conteúdo e chave de deduplicação."""

    def test_hash_conteudo_deterministico(self, tmp_path):
        arq = tmp_path / "a.txt"
        arq.write_text("conteudo")
        assert hash_conteudo(arq) == hash_conteudo(arq)

    def test_hash_muda_com_conteudo(self, tmp_path):
        a = tmp_path / "a.txt"
        b = tmp_path / "b.txt"
        a.write_text("um")
        b.write_text("outro")
        assert hash_conteudo(a) != hash_conteudo(b)

    def test_chave_inclui_nome_e_hash(self, tmp_path):
        a = tmp_path / "a.txt"
        b = tmp_path / "b.txt"
        a.write_text("igual")
        b.write_text("igual")
        # mesmo conteúdo, nomes diferentes -> chaves diferentes
        assert chave_arquivo(a) != chave_arquivo(b)

    def test_chave_extra_diferencia_estados(self, tmp_path):
        arq = tmp_path / "a.txt"
        arq.write_text("x")
        assert chave_arquivo(arq, "sem") != chave_arquivo(arq, "com")


class TestEstadoProcessados:
    """Persistência, poda e robustez do estado."""

    def test_marcar_e_consultar(self, tmp_path):
        estado = EstadoProcessados(tmp_path / "s.json")
        assert not estado.ja_processado("k1")
        estado.marcar("k1")
        assert estado.ja_processado("k1")
        assert len(estado) == 1

    def test_sobrevive_a_restart(self, tmp_path):
        """O ponto central: novo processo enxerga o que o anterior marcou."""
        caminho = tmp_path / "s.json"
        primeiro = EstadoProcessados(caminho)
        primeiro.marcar("k1")

        segundo = EstadoProcessados(caminho)
        assert segundo.ja_processado("k1")

    def test_nao_grava_arquivo_corrompido(self, tmp_path):
        caminho = tmp_path / "s.json"
        caminho.write_text("{isso nao e json")
        estado = EstadoProcessados(caminho)
        assert len(estado) == 0
        estado.marcar("k1")  # deve recuperar e gravar normalmente
        assert EstadoProcessados(caminho).ja_processado("k1")

    def test_poda_mantem_mais_recentes(self, tmp_path):
        estado = EstadoProcessados(tmp_path / "s.json", max_entradas=3)
        for i in range(5):
            estado.marcar(f"k{i}")
        assert len(estado) == 3
        assert estado.ja_processado("k4")
        assert not estado.ja_processado("k0")

    def test_limpar(self, tmp_path):
        estado = EstadoProcessados(tmp_path / "s.json")
        estado.marcar("k1")
        estado.limpar("k1")
        assert not estado.ja_processado("k1")

    def test_cria_diretorio_pai(self, tmp_path):
        estado = EstadoProcessados(tmp_path / "sub" / "dir" / "s.json")
        estado.marcar("k1")
        assert (tmp_path / "sub" / "dir" / "s.json").exists()

    def test_nao_deixa_arquivo_temporario(self, tmp_path):
        estado = EstadoProcessados(tmp_path / "s.json")
        estado.marcar("k1")
        assert list(tmp_path.glob("*.tmp")) == []

    def test_caminho_str_aceito(self, tmp_path):
        estado = EstadoProcessados(str(tmp_path / "s.json"))
        estado.marcar("k1")
        assert Path(tmp_path / "s.json").exists()
