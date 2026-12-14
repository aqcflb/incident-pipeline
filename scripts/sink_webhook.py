#!/usr/bin/env python3
"""
Sink de entrega para o ambiente local (stdlib, sem dependências).

Existe para que o docker compose funcione numa máquina limpa: sem um webhook
real de Google Chat/Slack configurado, o Handoff não entrega, entra em backoff
e o incidente nunca é marcado como processado. Este sink recebe o POST, grava
a entrega em /data/out/entregas e devolve 200 — que é o que o Handoff exige
para considerar o canal entregue.

Quem tiver um webhook de verdade só precisa preencher GOOGLE_CHAT_WEBHOOK_URL
no .env; o compose deixa de apontar para o sink.

Rotas:
  POST /hook        recebe a entrega (qualquer JSON), grava e responde 200
  GET  /health      200 {"status": "ok"}
  GET  /entregas    lista os arquivos já recebidos
"""
import json
import os
import tempfile
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

OUT_DIR = Path(os.getenv("SINK_OUT_DIR", "/data/out/entregas"))
PORT = int(os.getenv("SINK_PORT", "8080"))
MAX_BYTES = int(os.getenv("SINK_MAX_BYTES", "5242880"))


def _gravar_json_atomico(destino: Path, dados: dict[str, Any]) -> None:
    """tmp + os.replace: um leitor nunca vê o arquivo pela metade.

    `mkstemp` cria com modo 600, o que deixaria a entrega ilegível para quem
    está no host (`make ultima-entrega`). Ajusta para 664 e, quando roda como
    root dentro do container, aplica o UID/GID do host (SINK_UID/SINK_GID).
    """
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(destino.parent), prefix=f".{destino.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
        os.chmod(tmp, 0o664)
        if os.getuid() == 0:
            uid = int(os.getenv("SINK_UID", "0"))
            gid = int(os.getenv("SINK_GID", "0"))
            if uid or gid:
                os.chown(tmp, uid, gid)
        os.replace(tmp, destino)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class _SinkHandler(BaseHTTPRequestHandler):
    def _responder(self, codigo: int, corpo: dict[str, Any]) -> None:
        dados = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_GET(self) -> None:
        rota = self.path.split("?")[0]
        if rota in ("/health", "/"):
            self._responder(200, {"status": "ok", "agent": "sink"})
            return
        if rota == "/entregas":
            arquivos = sorted(p.name for p in OUT_DIR.glob("*.json")) if OUT_DIR.exists() else []
            self._responder(200, {"total": len(arquivos), "arquivos": arquivos})
            return
        self._responder(404, {"error": "not_found"})

    def do_POST(self) -> None:
        rota = self.path.split("?")[0]
        if rota != "/hook":
            self._responder(404, {"error": "not_found"})
            return

        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._responder(400, {"error": "invalid Content-Length"})
            return

        if tamanho <= 0:
            self._responder(400, {"error": "empty body"})
            return
        if tamanho > MAX_BYTES:
            self._responder(413, {"error": "payload too large", "max_bytes": MAX_BYTES})
            return

        bruto = self.rfile.read(tamanho)
        try:
            corpo: Any = json.loads(bruto or b"{}")
        except json.JSONDecodeError:
            corpo = {"raw": bruto.decode("utf-8", errors="replace")}

        ts = datetime.now(UTC)
        nome = f"entrega_{ts.strftime('%Y%m%dT%H%M%S%fZ')}_{uuid.uuid4().hex[:6]}.json"
        registro = {
            "recebido_em": ts.isoformat(),
            "rota": rota,
            "payload": corpo,
        }
        caminho = OUT_DIR / nome
        try:
            _gravar_json_atomico(caminho, registro)
        except OSError as e:
            self._responder(500, {"error": f"nao consegui gravar: {e}"})
            return

        # Resumo no log do container: é o que a pessoa vê em `make logs`.
        resumo = ""
        if isinstance(corpo, dict):
            for chave in ("text", "titulo"):
                if corpo.get(chave):
                    resumo = str(corpo[chave])[:120].replace("\n", " ")
                    break
        print(f"[sink] entrega recebida: {nome} {resumo}", flush=True)

        self._responder(200, {"status": "ok", "file": nome})

    def log_message(self, fmt: str, *args: Any) -> None:
        return


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    servidor = ThreadingHTTPServer(("0.0.0.0", PORT), _SinkHandler)
    servidor.daemon_threads = True
    print(f"[sink] ouvindo em :{PORT}, gravando em {OUT_DIR}", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        servidor.shutdown()
    finally:
        servidor.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
