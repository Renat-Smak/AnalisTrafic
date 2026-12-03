"""Монитор сетевой активности этого компьютера."""

import argparse
import json
import sys
import webbrowser
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from detector.monitor import LocalMonitor


ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("web/index.html", "text/html"),
    "/style.css": ("web/style.css", "text/css"),
    "/app.js": ("web/app.js", "text/javascript"),
}


class TrafficHandler(BaseHTTPRequestHandler):
    server_version = "TrafficAnalyzer/2.0"

    def reply(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def json_reply(self, status, result):
        body = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.reply(status, "application/json", body)

    def local_request(self):
        port = self.server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in allowed:
            self.json_reply(403, {"error": "Откройте программу по локальному адресу."})
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {f"http://{host}" for host in allowed}:
            self.json_reply(403, {"error": "Загрузите файл через страницу программы."})
            return False
        return True

    def do_GET(self):
        if not self.local_request():
            return
        path = urlsplit(self.path).path
        if path == "/api/status":
            self.json_reply(200, self.server.monitor.snapshot())
        elif path == "/favicon.ico":
            self.reply(204, "image/x-icon", b"")
        elif path in ASSETS:
            relative_path, content_type = ASSETS[path]
            self.reply(200, content_type, (ROOT / relative_path).read_bytes())
        else:
            self.json_reply(404, {"error": "Страница не найдена."})

    def do_POST(self):
        if not self.local_request():
            return
        self.json_reply(405, {"error": "Для наблюдения используются счётчики этого компьютера."})


class LocalServer(ThreadingHTTPServer):
    def server_close(self):
        super().server_close()
        self.monitor.stop_event.set()
        self.monitor.thread.join()


def create_server(port):
    if sys.platform != "win32":
        raise OSError("Монитор сетевых адаптеров требует Windows.")
    server = LocalServer(("127.0.0.1", port), TrafficHandler)
    server.monitor = LocalMonitor()
    server.monitor.thread.start()
    return server


def running_on(port):
    connection = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request("GET", "/api/status")
        response = connection.getresponse()
        return response.status == 200 and response.getheader("Server", "").startswith("TrafficAnalyzer/2.0 ")
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()


def open_interface(url):
    try:
        if webbrowser.open_new_tab(url):
            return
    except (OSError, webbrowser.Error):
        pass
    print(f"Откройте в браузере: {url}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765, help="порт сервера, 0 — свободный порт")
    parser.add_argument("--open", action="store_true", help="открыть приложение в браузере")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Номер порта должен быть от 0 до 65535.")
    if args.open and args.port and running_on(args.port):
        open_interface(f"http://127.0.0.1:{args.port}/")
        return 0
    try:
        server = create_server(args.port)
    except (OSError, ValueError, KeyError) as error:
        print(f"Не удалось запустить приложение: {error}", file=sys.stderr)
        return 1
    with server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Проверка трафика: {url}\nДля завершения нажмите Ctrl+C.", flush=True)
        if args.open:
            Thread(target=open_interface, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
