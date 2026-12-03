"""Rendering and HTTP checks for the local read-only dashboard."""

from datetime import UTC, datetime, timedelta, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import sys
from threading import Thread
from unittest.mock import Mock, patch

import pytest

from frontend import app
from switch_status import SwitchStatus


def snapshot(armed: bool | None = True) -> SwitchStatus:
    return SwitchStatus(
        armed=armed, last_heartbeat=None, scheduler="Active",
        next_action="Next <action> & evidence", repository="owner/<sample>",
    )


@pytest.mark.parametrize(("armed", "label"), [(True, "Armed"), (False, "Disarmed"), (None, "Unknown")])
def test_render_status(armed, label):
    page = app.render_status(snapshot(armed), datetime(2026, 12, 3, 10, tzinfo=UTC))
    assert f">{label}</p>" in page
    assert "Next &lt;action&gt; &amp; evidence" in page
    assert "owner/&lt;sample&gt;" in page
    assert "Active" in page
    assert "Last verified heartbeat</dt><dd>Unavailable" in page
    assert "Refresh status" in page


def test_timestamp_displays_verified_heartbeat_in_utc():
    time = datetime(2026, 12, 3, 12, 30, tzinfo=timezone(timedelta(hours=2)))
    status = SwitchStatus(armed=True, last_heartbeat=time, scheduler="Active",
                          next_action="Wait", repository=None)
    page = app.render_status(status, time)
    assert 'Last verified heartbeat</dt><dd><time datetime="2026-12-03T10:30:00+00:00">' in page
    assert "10:30:00 UTC" in page
    assert "Repository unavailable" in page


def test_local_dashboard_and_removed_prototype_routes(monkeypatch):
    status = Mock(side_effect=[snapshot(False), snapshot(True)])
    monkeypatch.setattr(app, "read_status", status)
    with ThreadingHTTPServer(("127.0.0.1", 0), app.StatusHandler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            for label in ("Disarmed", "Armed"):
                connection.request("GET", "/")
                response = connection.getresponse()
                assert response.status == 200
                assert response.getheader("Cache-Control") == "no-store"
                assert "frame-ancestors 'none'" in response.getheader("Content-Security-Policy")
                assert f">{label}</p>" in response.read().decode()
            for method, path, headers, expected in (
                ("GET", "/heartbeat", {}, 404),
                ("GET", "/correspondence", {}, 404),
                ("POST", "/heartbeat", {}, 501),
                ("POST", "/correspondence", {}, 501),
                ("GET", "/", {"Host": "outside.example"}, 403),
                ("GET", "/", {"Sec-Fetch-Site": "cross-site"}, 403),
            ):
                connection.request(method, path, headers=headers)
                response = connection.getresponse()
                response.read()
                assert response.status == expected
            assert status.call_count == 2
        finally:
            connection.close()
            server.shutdown()
            thread.join(5)


def test_main_starts_only_on_loopback(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["frontend.app"])
    with patch.object(app, "ThreadingHTTPServer") as constructor:
        server = constructor.return_value.__enter__.return_value
        server.server_port = 8000
        server.serve_forever.side_effect = KeyboardInterrupt
        app.main()
    constructor.assert_called_once_with(("127.0.0.1", 8000), app.StatusHandler)
    assert "http://127.0.0.1:8000/" in capsys.readouterr().out


def test_main_rejects_an_invalid_port(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["frontend.app", "--port", "65536"])
    with pytest.raises(SystemExit) as exc:
        app.main()
    assert exc.value.code == 2
