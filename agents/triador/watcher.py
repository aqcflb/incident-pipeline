#!/usr/bin/env python3
# ruff: noqa: I001  (sys.path.insert precisa preceder os imports locais)
"""
Watcher do Triador: /data/out/*_limpo.txt -> *.classificacao.json

Ignora *_limpo.classificacao*.json (saídas próprias) para não entrar em laço.
Estado: /data/.state/processed-triador.json
"""
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, "/app/agents/triador/src")

from triador.main import TriadorAgent

from agent_shared.schemas import AgenteRole, TriadorConfig
from agent_shared.watcher import rodar_watcher

logging.basicConfig(
    level=logging.INFO,
    format='{"timestamp": "%(asctime)s", "level": "%(levelname)s", "agent": "triador-watcher", "message": "%(message)s"}'
)
logger = logging.getLogger("triador-watcher")

DATA_DIR = Path(os.getenv("OUTPUT_PATH", "/data/out"))
STATE_DIR = Path(os.getenv("STATE_PATH", "/data/.state"))

agente = TriadorAgent(
    TriadorConfig(
        role=AgenteRole.TRIADOR,
        input_path=str(DATA_DIR),
        output_path=str(DATA_DIR),
        modelo_classificacao=os.getenv("MODELO_CLASSIFICACAO", "keyword"),
        threshold_confianca=float(os.getenv("THRESHOLD_CONFIANCA", "0.7")),
        palavras_chave_path=os.getenv("PALAVRAS_CHAVE_PATH") or None,
        log_level="INFO",
    )
)

# O triador grava "<stem>.classificacao.json"; sem este filtro o glob
# *_limpo*.txt casaria com "x_limpo.classificacao.txt" e afins.
def deve_processar(caminho: Path) -> bool:
    nome = caminho.name
    return nome.endswith("_limpo.txt") and ".classificacao" not in nome


def main() -> None:
    rodar_watcher(
        agent_name="triador",
        diretorio=DATA_DIR,
        padrao="*.txt",
        processar=agente.processar,
        estado_path=STATE_DIR / "processed-triador.json",
        deve_processar=deve_processar,
        porta_health=int(os.getenv("HEALTH_PORT", "8080")),
        logger=logger,
    )


if __name__ == "__main__":
    main()
