"""Small authenticated-ingress setup page for the AOSU Camera Suite app."""

from __future__ import annotations

import json
import os
import secrets
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PORT = 8099
STATUS_FILE = Path("/data/bootstrap.json")
INGRESS_PROXY = "172.30.32.2"
NONCE = secrets.token_urlsafe(24)


def page(status: dict[str, str]) -> bytes:
    """Render setup status without exposing supervisor credentials."""
    needs_restart = status.get("state") in {"installed", "upgraded"}
    state_title = escape(
        {
            "installed": "Integration installed",
            "upgraded": "Integration updated",
            "preserved": "Existing integration preserved",
            "error": "Integration setup needs attention",
        }.get(status.get("state", ""), "Integration setup")
    )
    state_copy = escape(
        status.get(
            "message",
            "Open the Home Assistant integration setup to continue.",
        )
    )
    restart_button = (
        '<button id="restart">Restart Home Assistant Core</button>'
        if needs_restart
        else ""
    )
    html = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>AOSU Camera Setup</title><style>"
        "body{margin:0;background:#253643;color:#f3f7fa;font:16px system-ui,sans-serif}"
        ".wrap{max-width:760px;margin:8vh auto;padding:24px}"
        ".card{padding:28px;border:1px solid #ffffff24;border-radius:18px;background:#ffffff0b}"
        "h1{font-size:28px;font-weight:550;margin:0 0 8px}p,li{color:#cedae2;line-height:1.55}"
        ".steps{margin:24px 0;padding-left:22px}.steps li{margin:12px 0}"
        "a,button{color:#163044;background:#d9edf8;border:0;border-radius:24px;"
        "padding:12px 18px;font:inherit;font-weight:600;text-decoration:none;cursor:pointer}"
        ".row{display:flex;gap:12px;flex-wrap:wrap;align-items:center}"
        ".state{margin:20px 0;padding:14px;border-radius:10px;background:#ffffff0d}"
        '#result{color:#c9d8e0;font-size:14px}</style><div class="wrap"><div class="card">'
        "<h1>AOSU Camera Suite</h1>"
        "<p>Install the camera integration and open its app-style Home Assistant panel.</p>"
        '<div class="state"><strong>'
        + state_title
        + "</strong><p>"
        + state_copy
        + '</p></div><ol class="steps">'
        "<li>When Home Assistant is back, add <strong>Tuya IPC P2P</strong> from "
        "Settings → Devices & services.</li>"
        "<li>Choose the AOSU linked-login option, sign in with your own account, "
        "and select the cameras.</li>"
        "<li>Open <strong>AOSU Camera</strong> from the Home Assistant sidebar.</li>"
        '</ol><div class="row">'
        + restart_button
        + '<a href="/config/integrations" target="_top">Open integrations</a></div>'
        '<p id="result"></p></div></div><script>'
        "const nonce="
        + json.dumps(NONCE)
        + ";const button=document.getElementById('restart');"
        "if(button)button.addEventListener('click',async()=>{"
        "button.disabled=true;document.getElementById('result').textContent="
        "'Requesting a Home Assistant Core restart…';"
        "try{const base=location.pathname.endsWith('/')?location.pathname:location.pathname+'/';"
        "const response=await fetch(base+'restart',{method:'POST',headers:{'Content-Type':'application/json'},"
        "body:JSON.stringify({nonce})});const result=await response.json();"
        "document.getElementById('result').textContent=result.message||'Restart requested.';"
        "}catch(error){document.getElementById('result').textContent="
        "'Restart request did not complete. Restart Home Assistant from Settings → System.';"
        "button.disabled=false;}});</script></html>"
    )
    return html.encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    """Serve ingress content only through the Supervisor ingress proxy."""

    server_version = "AOSUCameraSetup/0.1"

    def _allowed(self) -> bool:
        return self.client_address[0] == INGRESS_PROXY

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        """Serve the setup/status page through the Supervisor ingress proxy."""
        if not self._allowed():
            self._send(403, "text/plain; charset=utf-8", b"Ingress only")
            return
        try:
            status = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            status = {"state": "preserved"}
        self._send(200, "text/html; charset=utf-8", page(status))

    def do_POST(self) -> None:
        """Request a one-time Core restart after integration installation."""
        if not self._allowed() or not self.path.rstrip("/").endswith("/restart"):
            self._send(404, "application/json", b'{"message":"Not found"}')
            return
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 2048)
            payload = json.loads(self.rfile.read(length))
        except (ValueError, json.JSONDecodeError):
            self._send(400, "application/json", b'{"message":"Invalid request"}')
            return
        if not isinstance(payload, dict) or not secrets.compare_digest(
            str(payload.get("nonce", "")), NONCE
        ):
            self._send(403, "application/json", b'{"message":"Request rejected"}')
            return
        try:
            status = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            status = {}
        if status.get("state") not in {"installed", "upgraded"}:
            self._send(409, "application/json", b'{"message":"No restart is needed"}')
            return

        token = os.environ.get("SUPERVISOR_TOKEN")
        if not token:
            self._send(
                503,
                "application/json",
                b'{"message":"Supervisor API is unavailable"}',
            )
            return
        request = Request(
            "http://supervisor/core/restart",
            data=b"{}",
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=8):  # noqa: S310
                pass
        except HTTPError:
            self._send(
                503,
                "application/json",
                b'{"message":"Supervisor rejected the restart request"}',
            )
            return
        except (URLError, TimeoutError, OSError):
            # A successful restart may cut the proxy connection before the
            # Supervisor response reaches this app.
            self._send(
                202,
                "application/json",
                b'{"message":"Restart requested. This page may disconnect while Home Assistant starts."}',
            )
            return
        status["state"] = "preserved"
        status["message"] = (
            "Home Assistant is restarting with the installed integration."
        )
        STATUS_FILE.write_text(json.dumps(status), encoding="utf-8")
        self._send(
            202,
            "application/json",
            b'{"message":"Restart requested. Home Assistant is restarting."}',
        )

    def log_message(self, _format: str, *_args: object) -> None:
        """Avoid logging browser paths, ingress tokens, or request bodies."""


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()  # noqa: S104
