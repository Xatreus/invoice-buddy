"""Exercise the actual OpenAI SDK against loopback only. No secrets or paid calls."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from invoice_buddy.agent import answer_question
from invoice_buddy.llm_extraction import extract_invoice_with_llm
from invoice_buddy.mappers import invoice_to_db


def test_http_rate_limit_fallback_and_grounded_request(db, monkeypatch):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, payload))
            if self.path.startswith("/busy/"):
                self.send_response(429)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":{"message":"quota"}}')
                return
            if "response_format" in payload:
                content = json.dumps(
                    {
                        "invoice_number": "SDK-101",
                        "vendor": "Stationery",
                        "invoice_date": "2026-04-06",
                        "due_date": None,
                        "currency": "GBP",
                        "subtotal": "9.50",
                        "tax": "0.50",
                        "total": "10.00",
                        "line_items": [],
                    }
                )
            else:
                content = "GBP 10.00 in 2026."
            body = json.dumps(
                {
                    "id": "test",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "local",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            monkeypatch.setenv("OLLAMA_BASE_URL", base + "/busy/v1")
            monkeypatch.setenv("LMSTUDIO_BASE_URL", base + "/local/v1")
            monkeypatch.setenv("LMSTUDIO_API_KEY", "test-only")
            monkeypatch.setenv("OLLAMA_API_KEY", "test-only")
            monkeypatch.setenv("EXTRACTION_PROVIDERS", "ollama,lmstudio")
            monkeypatch.setenv("CHAT_PROVIDERS", "ollama,lmstudio")
            invoice = extract_invoice_with_llm(
                "Stationery SDK-101 2026-04-06 Subtotal GBP 9.50 Tax 0.50 Total GBP 10.00"
            )
            db.add(invoice_to_db(invoice))
            db.commit()
            result = answer_question(db, "How much did we spend?", currency="GBP")
        finally:
            server.shutdown()
            thread.join()
    assert result["provider"] == "lmstudio"
    assert result["answer"] == "GBP 10.00 in 2026."
    assert [item[0] for item in requests] == [
        "/busy/v1/chat/completions",
        "/local/v1/chat/completions",
    ] * 2
    context = json.loads(requests[-1][1]["messages"][1]["content"])
    assert context["ledger"][0]["yearly"] == {"2026": "10.00"}
