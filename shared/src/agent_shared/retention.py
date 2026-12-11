"""
Retenção e limpeza de artefatos antigos no PVC compartilhado.

Sem poda periódica, o PVC de 5Gi acumula `bruto*.txt`, `*_limpo.txt` e os JSONs
indefinidamente até lotar o disco. Esta rotina remove apenas arquivos com idade
superior a `retention_days`, ignorando arquivos ocultos/temporários e subdirs.
"""
import time
from pathlib import Path


def limpar_arquivos_antigos(
    diretorio: str | Path,
    retention_days: float,
    padroes: tuple[str, ...] = ("*.txt", "*.json"),
    agora: float | None = None,
) -> int:
    """Remove arquivos regulares mais antigos que `retention_days`.

    Devolve o total de arquivos removidos. `retention_days <= 0` desabilita a poda.
    """
    if retention_days <= 0:
        return 0

    base = Path(diretorio)
    if not base.is_dir():
        return 0

    corte = (agora if agora is not None else time.time()) - (retention_days * 86400.0)
    removidos = 0
    vistos: set[Path] = set()

    for padrao in padroes:
        for caminho in base.glob(padrao):
            if caminho in vistos or caminho.name.startswith("."):
                continue
            vistos.add(caminho)
            try:
                if not caminho.is_file():
                    continue
                if caminho.stat().st_mtime < corte:
                    caminho.unlink(missing_ok=True)
                    removidos += 1
            except OSError:
                continue

    return removidos
