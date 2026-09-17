"""Serve the progress UI locally (stdlib only).

Regenerates ui/data.json from the current outputs/ (so the dashboard never
goes stale), then serves the project root with http.server so the UI can
reach both ui/* and outputs/*. Open http://localhost:8000/ui/
"""

from __future__ import annotations

import functools
import http.server
import socketserver
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

PORT = 8000


def main() -> int:
    import progress_counts as PC

    if PC.main() != 0:
        return 1
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", PORT), handler) as httpd:
        print(f"serving {ROOT} at http://localhost:{PORT}/ui/")
        try:
            webbrowser.open(f"http://localhost:{PORT}/ui/")
        except Exception:  # noqa: BLE001 - headless is fine
            pass
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
