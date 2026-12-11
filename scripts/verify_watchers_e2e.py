#!/usr/bin/env python3
"""
Verificação ponta a ponta dos 4 watchers, com os processos reais em paralelo.

Simula o que acontece no PVC: um arquivo bruto entra e os quatro agentes, cada
um em seu processo, devem produzir limpo -> classificação -> análise -> handoff
na ordem correta, sem duplicar trabalho.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
TRABALHO = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/watcher-e2e")

ENTRADA = TRABALHO / "in"
SAIDA = TRABALHO / "out"
ESTADO = TRABALHO / ".state"

AGENTES = ["redator", "triador", "especialista", "handoff"]


class WebhookLocal:
    """Webhook (Google Chat) falso, em thread, que só responde 200 se receber payload."""

    def __init__(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        recebidas: list[dict] = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                tam = int(self.headers.get("Content-Length", 0))
                corpo = json.loads(self.rfile.read(tam) or b"{}")
                recebidas.append(corpo)
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                return

        self.porta = _porta_livre()
        self.servidor = ThreadingHTTPServer(("127.0.0.1", self.porta), Handler)
        self.recebidas = recebidas
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.porta}/services/teste"

    def parar(self) -> None:
        self.servidor.shutdown()
        self.servidor.server_close()


def _porta_livre() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ambiente(agente: str, porta: int, webhook: str) -> dict:
    env = dict(os.environ)
    env.update(
        {
            "PYTHONPATH": os.pathsep.join(
                [
                    str(RAIZ / "shared" / "src"),
                    str(RAIZ / "agents" / agente / "src"),
                ]
            ),
            "INPUT_PATH": str(ENTRADA),
            "OUTPUT_PATH": str(SAIDA),
            "STATE_PATH": str(ESTADO),
            "HEALTH_PORT": str(porta),
            "CANAIS": "google_chat",
            "GOOGLE_CHAT_WEBHOOK_URL": webhook,
            "USAR_LLM": "false",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def esperar(condicao, descricao: str, limite: float = 30.0) -> None:
    inicio = time.monotonic()
    while time.monotonic() - inicio < limite:
        if condicao():
            print(f"  ok: {descricao} ({time.monotonic() - inicio:.1f}s)")
            return
        time.sleep(0.4)
    raise SystemExit(f"TIMEOUT aguardando: {descricao}")


def main() -> int:
    shutil.rmtree(TRABALHO, ignore_errors=True)
    for d in (ENTRADA, SAIDA, ESTADO):
        d.mkdir(parents=True)

    webhook = WebhookLocal()
    procs = []
    for i, agente in enumerate(AGENTES):
        with open(TRABALHO / f"{agente}.log", "w", encoding="utf-8") as log:
            procs.append(
                subprocess.Popen(
                    [sys.executable, str(RAIZ / "agents" / agente / "watcher.py")],
                    env=ambiente(agente, 8090 + i, webhook.url),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            )
    print(f"watchers iniciados: {[p.pid for p in procs]}")

    try:
        esperar(lambda: all(_health(p) for p in (8090, 8091, 8092, 8093)), "4 endpoints /health")

        bruto = ENTRADA / "bruto_001.txt"
        bruto.write_text(
            "ERROR - senha=segredo123 token=abc456\n"
            "DAG exemplo_dag task task1 failed\n"
            "Scheduler heartbeat missed\n"
        )

        classif = SAIDA / "bruto_001_limpo.classificacao.json"
        analise = SAIDA / "bruto_001_limpo.classificacao.analise.json"
        handoff = SAIDA / "bruto_001_limpo.classificacao.handoff.json"

        esperar(classif.exists, "classificação gerada")
        esperar(analise.exists, "análise do especialista gerada")
        esperar(handoff.exists, "handoff gerado")

        limpo = (SAIDA / "bruto_001_limpo.txt").read_text()
        assert "segredo123" not in limpo and "abc456" not in limpo, "segredos não redatados"

        payload = json.loads(handoff.read_text())
        assert payload.get("causa_raiz"), "handoff saiu SEM causa raiz (ordem quebrada)"
        assert payload.get("solucao_sugerida"), "handoff saiu sem solução"

        # O teste antigo só verificava artefato em disco e passava verde mesmo
        # com ZERO entregas. Aqui exigimos que o webhook tenha recebido.
        esperar(lambda: len(webhook.recebidas) >= 1, "mensagem entregue ao webhook")
        enviado = json.dumps(webhook.recebidas[0])
        assert "airflow" in enviado.lower(), "payload entregue não descreve o incidente"
        assert "exemplo_dag" in enviado, "conteúdo sanitizado do log não chegou ao webhook"
        assert "segredo123" not in enviado and "abc456" not in enviado, "segredo vazou no webhook"
        assert "conteúdo não disponível" not in payload.get("descricao", ""), (
            "handoff não carregou conteúdo limpo do record sidecar"
        )

        # Idempotência: nada deve ser reprocessado nas próximas varreduras.
        antes = {p.name: p.stat().st_mtime_ns for p in SAIDA.glob("*.json")}
        time.sleep(6)
        depois = {p.name: p.stat().st_mtime_ns for p in SAIDA.glob("*.json")}
        assert antes == depois, "algum arquivo foi reprocessado (mtime mudou)"

        mano = json.loads((ESTADO / "processed-handoff.json").read_text())["chaves"]
        assert len(mano) == 1, f"handoff deveria ter 1 chave, tem {len(mano)}"

        print("\n=== E2E OK ===")
        print("causa_raiz:", payload["causa_raiz"])
        print("dominio:", payload["dominio"], "| severidade:", payload["severidade"])
        return 0
    finally:
        webhook.parar()
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


def _health(porta: int) -> bool:
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{porta}/health", timeout=2) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001 - probe de porta livre
        return False


if __name__ == "__main__":
    sys.exit(main())
