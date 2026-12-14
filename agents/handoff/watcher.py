#!/usr/bin/env python3
# ruff: noqa: I001  (sys.path.insert precisa preceder os imports locais)
"""
Watcher do Handoff: *.classificacao.json -> *.classificacao.handoff.json

Ordem importa: só envia quando o incidente está pronto para entrega, ou seja:
  - classificação não ambígua  -> pode ir direto;
  - classificação ambígua      -> espera existir a *.analise.json.

Sem essa espera o handoff dispararia em paralelo com o especialista e o
ticket sairia sem causa raiz. Enquanto a análise não chega, o arquivo é
apenas adiado (não marcado como processado).

Alterar CANAIS no ambiente muda os canais; default = slack.
Estado: /data/.state/processed-handoff.json
"""
import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, "/app/agents/handoff/src")

from handoff.main import HandoffAgent

from agent_shared.schemas import AgenteRole, HandoffConfig
from agent_shared.watcher import rodar_watcher

logging.basicConfig(
    level=logging.INFO,
    format='{"timestamp": "%(asctime)s", "level": "%(levelname)s", "agent": "handoff-watcher", "message": "%(message)s"}'
)
logger = logging.getLogger("handoff-watcher")

DATA_DIR = Path(os.getenv("OUTPUT_PATH", "/data/out"))
STATE_DIR = Path(os.getenv("STATE_PATH", "/data/.state"))

canais = [c.strip() for c in os.getenv("CANAIS", "slack").split(",") if c.strip()]

agente = HandoffAgent(
    HandoffConfig(
        role=AgenteRole.HANDOFF,
        input_path=str(DATA_DIR),
        output_path=str(DATA_DIR),
        canais=[c for c in canais if c in ("jira", "slack", "email", "teams", "google_chat", "discord")],
        slack_webhook_url=os.getenv("SLACK_WEBHOOK_URL", ""),
        google_chat_webhook_url=os.getenv("GOOGLE_CHAT_WEBHOOK_URL", ""),
        discord_webhook_url=os.getenv("DISCORD_WEBHOOK_URL", ""),
        jira_project_key=os.getenv("JIRA_PROJECT_KEY", "INC"),
        log_level="INFO",
    )
)


def caminho_analise(classif_path: Path) -> Path:
    # "<x>_limpo.classificacao.json" -> "<x>_limpo.classificacao.analise.json"
    return classif_path.with_name(classif_path.stem + ".analise.json")


def deve_processar(classif_path: Path) -> bool:
    with open(classif_path, encoding="utf-8") as f:
        dados = json.load(f)
    if dados.get("ambíguo") is not True:
        return True
    if caminho_analise(classif_path).exists():
        return True
    logger.debug("aguardando analise do especialista para %s", classif_path.name)
    return False


def processar(classif_path: Path) -> None:
    analise = caminho_analise(classif_path)
    agente.processar(classif_path, analise if analise.exists() else None)


def _retention_days() -> float:
    """Dias de retenção dos artefatos no diretório observado.

    `retention_days=0` desliga a poda (default seguro: nunca apaga nada sem
    configuração explícita). `RETENTION_DAYS` é lida aqui porque o parâmetro
    existia em `rodar_watcher` mas nunca era passado por nenhum watcher — ou
    seja, a retenção do PVC não tinha como ser ligada em produção.
    """
    try:
        return float(os.getenv("RETENTION_DAYS", "0"))
    except ValueError:
        logger.warning("RETENTION_DAYS inválido; retenção desligada")
        return 0.0


def main() -> None:
    rodar_watcher(
        agent_name="handoff",
        diretorio=DATA_DIR,
        padrao="*.classificacao.json",
        processar=processar,
        estado_path=STATE_DIR / "processed-handoff.json",
        deve_processar=deve_processar,
        porta_health=int(os.getenv("HEALTH_PORT", "8080")),
        retention_days=_retention_days(),
        logger=logger,
    )


if __name__ == "__main__":
    main()
