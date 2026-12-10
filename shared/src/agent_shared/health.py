"""
Servidor HTTP mínimo de health/liveness para os watchers dos agentes.

Os agentes da Fase 1 são processos de polling, sem API. Mesmo assim precisam
expor algo para o HEALTHCHECK do Docker e para as probes do Kubernetes — sem
isso um pod fica `unhealthy` ou nunca fica `Ready`.

Usa apenas `http.server` da stdlib: nenhuma dependência nova na imagem.
Roda em uma thread daemon; o laço de polling continua na thread principal.
"""
import json
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class _HealthHandler(BaseHTTPRequestHandler):
    """Atende GET /health e GET /. Qualquer outra rota responde 404."""

    agent_name: str = "agent"
    iniciado_em: float = 0.0
    get_stats: Callable[[], dict[str, Any]] | None = None

    def do_GET(self) -> None:
        if self.path.split("?")[0] not in ("/health", "/"):
            self._responder(404, {"status": "not_found", "path": self.path})
            return

        corpo: dict[str, Any] = {
            "status": "ok",
            "agent": self.agent_name,
            "uptime_seconds": round(time.monotonic() - self.iniciado_em, 1),
        }
        if self.get_stats is not None:
            try:
                corpo.update(self.get_stats())
            except Exception as e:  # noqa: BLE001 - métrica quebrada não pode derrubar o liveness
                corpo["stats_error"] = str(e)
        self._responder(200, corpo)

    def _responder(self, codigo: int, corpo: dict[str, Any]) -> None:
        dados = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def log_message(self, fmt: str, *args: Any) -> None:
        # Silencia o log padrão (uma linha por probe a cada 10s poluiria o Loki).
        return


def iniciar_health_server(
    agent_name: str,
    port: int = 8080,
    get_stats: Callable[[], dict[str, Any]] | None = None,
) -> ThreadingHTTPServer:
    """
    Sobe o servidor de health em thread daemon e devolve o objeto servidor.

    Se a porta estiver ocupada (ex.: outro agente no mesmo ambiente local), a
    falha é logada e o watcher segue operando sem health — o objetivo é não
    impedir o processamento por causa de observabilidade.
    """
    handler = type(
        "HealthHandler",
        (_HealthHandler,),
        {
            "agent_name": agent_name,
            "iniciado_em": time.monotonic(),
            "get_stats": staticmethod(get_stats) if get_stats else None,
        },
    )

    servidor = ThreadingHTTPServer(("0.0.0.0", port), handler)
    servidor.daemon_threads = True
    threading.Thread(
        target=servidor.serve_forever,
        name=f"health-{agent_name}",
        daemon=True,
    ).start()
    return servidor
