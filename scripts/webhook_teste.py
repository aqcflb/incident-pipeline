#!/usr/bin/env python3
"""
Webhook de teste que conta entregas. Usado para provar que 3 réplicas do
handoff não duplicam o ticket (B-01).

Escuta em 0.0.0.0:9999, responde 200 como o Google Chat, e registra cada
payload recebido em /tmp/webhook-entregas.jsonl e no stdout.
"""
import json
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG = "/tmp/webhook-entregas.jsonl"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        tam = int(self.headers.get("Content-Length", 0))
        corpo = self.rfile.read(tam)
        try:
            payload = json.loads(corpo)
        except json.JSONDecodeError:
            payload = {"_raw": corpo.decode("utf-8", "replace")}

        titulo = ""
        if "cardsV2" in payload:
            titulo = payload["cardsV2"][0]["card"]["header"]["title"]

        registro = {
            "quando": datetime.now().isoformat(timespec="seconds"),
            "de": self.headers.get("User-Agent", "?"),
            "origem": self.client_address[0],
            "titulo": titulo,
            "bytes": len(corpo),
        }
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
        print(f"ENTREGA {registro['quando']} de {registro['origem']}: {titulo}", flush=True)

        # Resposta igual à do Google Chat em sucesso.
        resp = json.dumps({"name": "spaces/teste/messages/1"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)

    def log_message(self, *args):
        return


if __name__ == "__main__":
    porta = int(sys.argv[1]) if len(sys.argv) > 1 else 9999
    print(f"webhook de teste em 0.0.0.0:{porta}, log em {LOG}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", porta), Handler).serve_forever()
