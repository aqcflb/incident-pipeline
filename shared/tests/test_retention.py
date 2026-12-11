"""
Testes para retenção/limpeza periódica de artefatos no PVC.
"""
import os

from agent_shared.retention import limpar_arquivos_antigos


class TestRetention:
    """Garante poda de arquivos expirados sem tocar em ocultos ou recentes."""

    def test_remove_apenas_arquivos_antigos(self, tmp_path):
        agora = 1_700_000_000.0
        antigo = tmp_path / "bruto_old.txt"
        recente = tmp_path / "bruto_new.txt"
        oculto = tmp_path / ".state.json"

        for arq in (antigo, recente, oculto):
            arq.write_text("x", encoding="utf-8")

        # 10 dias atrás para antigo e oculto; 1 dia atrás para recente
        dez_dias = agora - (10 * 86400)
        um_dia = agora - (1 * 86400)
        os.utime(antigo, (dez_dias, dez_dias))
        os.utime(oculto, (dez_dias, dez_dias))
        os.utime(recente, (um_dia, um_dia))

        removidos = limpar_arquivos_antigos(tmp_path, retention_days=7, agora=agora)

        assert removidos == 1
        assert not antigo.exists()
        assert recente.exists()
        assert oculto.exists()

    def test_retention_zero_nao_remove_nada(self, tmp_path):
        arq = tmp_path / "antigo.json"
        arq.write_text("{}", encoding="utf-8")
        os.utime(arq, (1000.0, 1000.0))

        assert limpar_arquivos_antigos(tmp_path, retention_days=0) == 0
        assert arq.exists()
