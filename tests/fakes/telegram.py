"""Поддельный Telegram: складывает сообщения в список и файл.

python3 tests/fakes/telegram.py 18811 сообщения.jsonl
"""

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Всё, что Telegram принимает в разметке HTML из нашего сообщения.
MARKUP = re.compile(r"</?b>|&(?:lt|gt|amp);")
CHAT = {"id": 42, "type": "private", "first_name": "Ирина"}


class FakeTelegram(ThreadingHTTPServer):
    """Отвечает как Bot API. refuse — код отказа вместо ответа на sendMessage."""

    def __init__(self, port=0, log=None):
        super().__init__(("127.0.0.1", port), _Handler)
        self.messages = []
        self.refuse = None
        self.log = log

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    def answer(self, method, fields):
        if method == "getMe":
            return {"username": "utro_test_bot"}
        if method == "getUpdates":
            return [{"update_id": 1, "message": {"chat": CHAT, "text": "привет"}}]
        self.messages.append(fields["text"])
        if self.log:
            with Path(self.log).open("a", encoding="utf-8") as log:
                log.write(json.dumps(fields, ensure_ascii=False) + "\n")
        return {"message_id": len(self.messages)}


def is_broken_markup(fields):
    """Telegram отклоняет сообщение, если в нём лишние «<» или «&»."""
    text = MARKUP.sub("", fields["text"])
    return fields.get("parse_mode") != "HTML" or "<" in text or "&" in text


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        fields = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        method = self.path.rsplit("/", 1)[1]
        refused = self.server.refuse if method == "sendMessage" else None
        if method == "sendMessage" and is_broken_markup(fields):
            refused = 400
        status = refused or 200
        body = {"ok": False} if refused else {"result": self.server.answer(method, fields)}
        text = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)

    def log_message(self, *_args):
        pass


if __name__ == "__main__":
    FakeTelegram(int(sys.argv[1]), sys.argv[2]).serve_forever()
