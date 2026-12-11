#!/usr/bin/env python3
# ruff: noqa: I001  (sys.path.insert precisa preceder os imports locais)
"""
Watcher do Redator: /data/in/bruto*.txt -> /data/out/*_limpo.txt

Estado de idempotência em /data/.state/processed-redator.json.
"""
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, "/app/agents/redator/src")

from redator.main import RedatorAgent

from agent_shared.schemas import AgenteRole, RedatorConfig
from agent_shared.utils import carregar_padroes_customizados
from agent_shared.watcher import rodar_watcher

logging.basicConfig(
    level=logging.INFO,
    format='{"timestamp": "%(asctime)s", "level": "%(levelname)s", "agent": "redator-watcher", "message": "%(message)s"}'
)
logger = logging.getLogger("redator-watcher")

IN_DIR = Path(os.getenv("INPUT_PATH", "/data/in"))
OUT_DIR = Path(os.getenv("OUTPUT_PATH", "/data/out"))
STATE_DIR = Path(os.getenv("STATE_PATH", "/data/.state"))
PADROES_CUSTOMIZADOS = carregar_padroes_customizados(
    caminho=os.getenv("PADROES_CUSTOMIZADOS_PATH"),
    inline=os.getenv("PADROES_CUSTOMIZADOS"),
)

agente = RedatorAgent(
    RedatorConfig(
        role=AgenteRole.REDATOR,
        input_path=str(IN_DIR),
        output_path=str(OUT_DIR),
        padroes_customizados=PADROES_CUSTOMIZADOS,
        log_level="INFO",
    )
)


def processar(bruto_path: Path) -> None:
    limpo_path = OUT_DIR / f"{bruto_path.stem}_limpo.txt"
    agente.processar(bruto_path, limpo_path)


def main() -> None:
    rodar_watcher(
        agent_name="redator",
        diretorio=IN_DIR,
        padrao="bruto*.txt",
        processar=processar,
        estado_path=STATE_DIR / "processed-redator.json",
        porta_health=int(os.getenv("HEALTH_PORT", "8080")),
        logger=logger,
    )


if __name__ == "__main__":
    main()
