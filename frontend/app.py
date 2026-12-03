"""Local read-only dashboard. Start from the checkout with python -m frontend.app."""

import argparse
from datetime import UTC, datetime
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from switch_status import SwitchStatus, read_status


STYLE = """
:root {
    color-scheme: light;
    --paper: #f3eee2; --ink: #1b2330; --muted: #545a62; --line: #b7ad99;
    --serif: "Newsreader", "Iowan Old Style", Georgia, serif;
    --mono: "IBM Plex Mono", ui-monospace, Menlo, monospace;
}
* { box-sizing: border-box; }
body {
    margin: 0; background: var(--paper); color: var(--ink);
    font: 1.15rem/1.5 var(--serif);
}
main { width: min(52rem, 100%); margin: 0 auto; padding: clamp(1.25rem, 6vw, 4rem); }
header, footer {
    display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between;
    gap: .4rem 1.25rem; padding: .8rem 0; font: .85rem/1.5 var(--mono);
}
header { border-block: 1px solid var(--ink); }
header strong { font: bold 1.1rem/1.4 var(--serif); }
.repo { overflow-wrap: anywhere; color: var(--muted); }
h1 { margin: 2rem 0 0; font: inherit; }
.mode {
    margin: .15rem 0 1.8rem; font-size: clamp(2.8rem, 10vw, 5.5rem);
    line-height: 1.05; letter-spacing: -.05em; overflow-wrap: anywhere;
}
.armed { color: #812e20; }
.disarmed { color: #435b45; }
dl { margin: 0; }
dl > div { border-top: 1px solid var(--line); padding: 1.15rem 0; }
dt { margin: 0 0 .45rem; color: var(--muted); font: .85rem/1.4 var(--mono); }
dd { margin: 0; max-width: 62ch; overflow-wrap: anywhere; }
time { font-variant-numeric: tabular-nums; }
footer { margin-top: 1.5rem; border-top: 3px double var(--ink); color: var(--muted); }
a { color: var(--ink); text-underline-offset: .2em; }
a:focus-visible { outline: 2px solid currentColor; outline-offset: 3px; }
"""


def utc_time(value: datetime) -> str:
    """Render a machine-readable datetime and its visible UTC counterpart."""
    value = value.astimezone(UTC)
    return f'<time datetime="{value.isoformat()}">{value:%Y-%m-%d %H:%M:%S} UTC</time>'


def render_status(status: SwitchStatus, checked_at: datetime) -> str:
    """Render only the status projection, with all repository data escaped."""
    mode = {True: "Armed", False: "Disarmed", None: "Unknown"}[status.armed]
    heartbeat = utc_time(status.last_heartbeat) if status.last_heartbeat else "Unavailable"
    repository = escape(status.repository) if status.repository else "Repository unavailable"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Switch status · Dead Man’s Switch</title><style>{STYLE}</style></head>
<body><main>
<header><strong>Dead Man’s Switch</strong><span class="repo">{repository}</span></header>
<h1>Switch status</h1>
<p class="mode {mode.lower()}">{mode}</p>
<dl>
<div><dt>Last verified heartbeat</dt><dd>{heartbeat}</dd></div>
<div><dt>Scheduled workflow</dt><dd>{escape(status.scheduler)}</dd></div>
<div><dt>Next action</dt><dd>{escape(status.next_action)}</dd></div>
</dl>
<footer><span>Checked {utc_time(checked_at)}</span><a href="/">Refresh status</a></footer>
</main></body></html>"""


class StatusHandler(BaseHTTPRequestHandler):
    """Serve the dashboard only on its own local origin."""

    def do_GET(self) -> None:
        port = self.server.server_address[1]
        allowed_hosts = {"127.0.0.1", "localhost", f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host", "") not in allowed_hosts or self.headers.get("Sec-Fetch-Site") == "cross-site":
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if self.path != "/":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        page = render_status(read_status(), datetime.now(UTC)).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(page)


def main() -> None:
    parser = argparse.ArgumentParser(description="Show read-only switch status on this computer.")
    parser.add_argument("--port", type=int, default=8000, help="Local port (default 8000).")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    with ThreadingHTTPServer(("127.0.0.1", args.port), StatusHandler) as server:
        print(f"Open http://127.0.0.1:{server.server_port}/ to view switch status.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
