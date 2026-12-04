import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PKGS_DIR = os.path.join(BASE_DIR, "pkgs")
INDEX_FILE = os.path.join(BASE_DIR, "index.json")
HTML_FILE = os.path.join(BASE_DIR, "index.html")

os.makedirs(PKGS_DIR, exist_ok=True)

# يبدأ الفهرس فارغاً كما اتفقنا
if not os.path.exists(INDEX_FILE):
    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump({"packages": {}}, f, ensure_ascii=False, indent=2)


def is_valid_pkg_name(name: str) -> bool:
    return bool(re.fullmatch(r"[a-zA-Z0-9_-]{2,32}", name))


def looks_like_python_wrapper(code: str) -> bool:
    # منع المكتبات التي تحاول استيراد مكتبات بايثون مباشرة
    forbidden_patterns = [
        r"^\s*import\s+\w+",
        r"^\s*from\s+\w+\s+import\s+",
        r"__import__",
    ]
    for line in code.splitlines():
        for pat in forbidden_patterns:
            if re.search(pat, line):
                return True
    return False


class KarasRegistryHandler(BaseHTTPRequestHandler):
    def _send_json(self, status_code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, filepath: str, content_type: str):
        if not os.path.exists(filepath):
            self.send_error(404, "Not Found")
            return
        with open(filepath, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        clean_path = self.path.split("?", 1)[0]

        if clean_path in ("/", "/index.html"):
            self._send_file(HTML_FILE, "text/html; charset=utf-8")
        elif clean_path == "/index.json":
            self._send_file(INDEX_FILE, "application/json; charset=utf-8")
        elif clean_path.startswith("/pkgs/") and clean_path.endswith(".kg"):
            pkg_filename = os.path.basename(clean_path)
            if not is_valid_pkg_name(pkg_filename[:-3]):
                self.send_error(400, "Invalid package name")
                return
            self._send_file(
                os.path.join(PKGS_DIR, pkg_filename),
                "text/plain; charset=utf-8",
            )
        else:
            self.send_error(404, "Not Found")

    def do_POST(self):
        clean_path = self.path.split("?", 1)[0]
        if clean_path != "/api/publish":
            self.send_error(404, "Not Found")
            return

        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length <= 0 or content_length > 200_000:
            self._send_json(400, {"ok": False, "error": "Invalid payload size"})
            return

        try:
            raw_body = self.rfile.read(content_length).decode("utf-8")
            data = json.loads(raw_body)
        except Exception:
            self._send_json(400, {"ok": False, "error": "Invalid JSON"})
            return

        name = str(data.get("name", "")).strip()
        description = str(data.get("description", "")).strip()
        code = str(data.get("code", "")).strip()

        if not is_valid_pkg_name(name):
            self._send_json(
                400,
                {
                    "ok": False,
                    "error": "Package name must be 2-32 chars (letters, numbers, _, -).",
                },
            )
            return

        if not description:
            self._send_json(400, {"ok": False, "error": "Description is required."})
            return

        if not code:
            self._send_json(400, {"ok": False, "error": "Karas (.kg) code is required."})
            return

        if looks_like_python_wrapper(code):
            self._send_json(
                400,
                {
                    "ok": False,
                    "error": "Python imports are not allowed. Write native Karas (.kg) code.",
                },
            )
            return

        with open(INDEX_FILE, "r", encoding="utf-8") as f:
            index_data = json.load(f)

        packages = index_data.setdefault("packages", {})
        if name in packages:
            self._send_json(409, {"ok": False, "error": f"Package '{name}' already exists."})
            return

        pkg_filename = f"{name}.kg"
        pkg_path = os.path.join(PKGS_DIR, pkg_filename)
        with open(pkg_path, "w", encoding="utf-8") as f:
            f.write(code + "\n")

        host = self.headers.get("Host", "localhost:8000")
        scheme = "https" if self.headers.get("X-Forwarded-Proto") == "https" else "http"
        pkg_url = f"{scheme}://{host}/pkgs/{pkg_filename}"

        packages[name] = {
            "url": pkg_url,
            "description": description,
        }

        with open(INDEX_FILE, "w", encoding="utf-8") as f:
            json.dump(index_data, f, ensure_ascii=False, indent=2)

        self._send_json(
            201,
            {
                "ok": True,
                "package": name,
                "url": pkg_url,
                "install_command": f"karas install {name}",
            },
        )

    def log_message(self, format, *args):
        return


def run_server(host="0.0.0.0", port=8000):
    server = ThreadingHTTPServer((host, port), KarasRegistryHandler)
    print(f"Karas Registry running at http://{host}:{port}")
    print(f"Index URL: http://{host}:{port}/index.json")
    server.serve_forever()


if __name__ == "__main__":
    run_server()
