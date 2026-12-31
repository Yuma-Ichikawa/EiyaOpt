"""An AI server with fixed answers, for tests and the Studio smoke test."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FACTORY = """# rule 1
make = {p["product"]: integer("make", p["product"], max=p["demand"]) for p in products}
for r in stock:
    limit(f"{r['resource']}", total(u["hours"] * make[u["product"]] for u in use if u["resource"] == r["resource"]) <= r["available"])
maximize(total(p["profit"] * make[p["product"]] for p in products))"""


def reading(**change):
    return {
        "title": "Weekly production",
        "understanding": "How many of each product to make for the highest profit.",
        "lines": [
            {"sentence": 1, "kind": "goal", "meaning": ""},
            {"sentence": 2, "kind": "rule", "meaning": "Wood and labour are limited"},
            *({"sentence": i, "kind": "background", "meaning": ""} for i in range(3, 60)),
        ],
        "table_rules": [],
        "assumptions": ["Everything produced is sold"], "questions": [], "unit": "USD",
    } | change  # fmt: skip


def review(**change):
    return {
        "problem": "", "verdict": "right", "recipe": "", "summary": "Make mostly chairs and shelves.",
        "actions": ["Order more wood"], "cautions": ["Is the demand certain?"],
    } | change  # fmt: skip


class Fake:
    """Hands out the replies in order and remembers the requests."""

    def __init__(self, *replies, port=0, delay=0.0):
        self.replies, self.requests = list(replies), []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                data = json.dumps({"data": [{"id": "fake"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append(body)
                name = body.get("response_format", {}).get("json_schema", {}).get("name")
                if fake.replies:
                    reply = fake.replies.pop(0)
                else:
                    rest = {
                        "lines": [
                            {"sentence": i, "kind": "background", "meaning": ""}
                            for i in range(1, 60)
                        ]
                    }
                    made = {"Review": review, "Reading": reading, "Addition": lambda: rest}
                    reply = made[name]() if name else f"```python\n{FACTORY}\n```"
                text = reply if isinstance(reply, str) else json.dumps(reply)
                endless = text == "ENDLESS"
                self.send_response(200)
                self.end_headers()
                for i in range(0, len(text), 40):
                    piece = {"choices": [{"delta": {"content": text[i : i + 40]}}]}
                    self.wfile.write(f"data: {json.dumps(piece)}\n\n".encode())
                    self.wfile.flush()
                    if delay:
                        threading.Event().wait(delay)
                if endless:
                    stop = {"choices": [{"delta": {}, "finish_reason": "length"}]}
                    self.wfile.write(f"data: {json.dumps(stop)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


if __name__ == "__main__":
    import sys

    fake = Fake(port=int(sys.argv[1]), delay=float(sys.argv[2]) if len(sys.argv) > 2 else 0.02)
    print(fake.url, flush=True)
    threading.Event().wait()
