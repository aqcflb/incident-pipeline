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


def _escapar_label(valor: str) -> str:
    return valor.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def renderizar_metricas_prometheus(
    agent_name: str,
    uptime_seconds: float,
    stats: dict[str, Any] | None = None,
) -> str:
    """Renderiza métricas em formato de texto Prometheus (exposition 0.0.4)."""
    dados = stats or {}
    label = f'agent="{_escapar_label(agent_name)}"'
    linhas = [
        "# HELP agent_pipeline_processed_total Total de artefatos processados nesta sessao.",
        "# TYPE agent_pipeline_processed_total counter",
        f"agent_pipeline_processed_total{{{label}}} {int(dados.get('processados_nesta_sessao', 0))}",
        "# HELP agent_pipeline_failures_total Total de falhas nesta sessao.",
        "# TYPE agent_pipeline_failures_total counter",
        f"agent_pipeline_failures_total{{{label}}} {int(dados.get('falhas_nesta_sessao', 0))}",
        "# HELP agent_pipeline_retry_pending Arquivos atualmente aguardando retry.",
        "# TYPE agent_pipeline_retry_pending gauge",
        f"agent_pipeline_retry_pending{{{label}}} {int(dados.get('em_espera_de_retry', 0))}",
        "# HELP agent_pipeline_known_files Total de arquivos conhecidos no estado persistente.",
        "# TYPE agent_pipeline_known_files gauge",
        f"agent_pipeline_known_files{{{label}}} {int(dados.get('arquivos_conhecidos', 0))}",
        "# HELP agent_uptime_seconds Tempo de execucao do watcher em segundos.",
        "# TYPE agent_uptime_seconds gauge",
        f"agent_uptime_seconds{{{label}}} {round(uptime_seconds, 1)}",
    ]
    return "\n".join(linhas) + "\n"


class _HealthHandler(BaseHTTPRequestHandler):
    """Atende GET /health, GET / e GET /metrics. Qualquer outra rota responde 404."""

    agent_name: str = "agent"
    iniciado_em: float = 0.0
    get_stats: Callable[[], dict[str, Any]] | None = None

    def do_GET(self) -> None:
        rota = self.path.split("?")[0]
        if rota == "/metrics":
            stats: dict[str, Any] = {}
            if self.get_stats is not None:
                try:
                    stats = self.get_stats()
                except Exception:  # noqa: BLE001 - falha em stats não quebra scrape
                    stats = {}
            texto = renderizar_metricas_prometheus(
                self.agent_name,
                time.monotonic() - self.iniciado_em,
                stats,
            )
            dados = texto.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)
            return

        if rota not in ("/health", "/"):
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
