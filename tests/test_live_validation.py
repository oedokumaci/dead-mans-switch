"""Safety boundaries for evidence, template inputs and operator-visible diagnostics."""

from __future__ import annotations

import io
import json
import smtplib
import traceback
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from urllib.parse import parse_qs, urlparse

import pytest

import dead_mans_switch as dms
from tests.conftest import gh_event, make_template


def consult_public_activity():
    return dms._has_recent_public_activity(
        username="alice",
        token=None,
        since=datetime.now(timezone.utc) - timedelta(days=1),
        dms_repo_full_name="alice/switch",
        author_patterns=[],
        message_patterns=[],
    )


@pytest.mark.parametrize(
    "broken",
    [
        None,
        {},
        {"type": None},
        {"type": ""},
        {"actor": None},
        {"actor": {}},
        {"actor": {"login": ""}},
        {"repo": None},
        {"repo": {}},
        {"repo": {"name": ""}},
        {"created_at": None},
        {"created_at": "not a timestamp"},
        {"created_at": "2025-01-01"},
    ],
)
def test_incomplete_event_holds_without_hiding_positive_evidence(fake_github_events, broken):
    event = None if broken is None else gh_event() | broken
    if broken == {}:
        event = {}
    fake_github_events.events = [event]
    assert consult_public_activity() is None
    fake_github_events.events.append(gh_event())
    assert consult_public_activity() is True


def test_other_actor_and_feed_limit(fake_github_events):
    other = gh_event(login="another-user")
    fake_github_events.events = [other]
    assert consult_public_activity() is False
    fake_github_events.events = [other] * 300
    assert consult_public_activity() is None
    fake_github_events.events[-1] = gh_event(
        login="another-user", created_at=datetime.now(timezone.utc) - timedelta(days=2)
    )
    assert consult_public_activity() is False
    fake_github_events.events = [gh_event(event_type="WatchEvent")] * 300
    assert consult_public_activity() is None


@pytest.mark.parametrize("sizes", [(100, 1), (100, 100, 100)])
def test_fetches_numbered_pages_through_end_or_api_limit(monkeypatch, sizes):
    opener = Mock()
    pages = [[{"id": f"{i}-{j}"} for j in range(size)] for i, size in enumerate(sizes)]
    opener.open.side_effect = [io.BytesIO(json.dumps(page).encode()) for page in pages]
    monkeypatch.setattr(dms, "_build_opener", lambda: opener)
    assert dms._fetch_public_events("alice", None) == [event for page in pages for event in page]
    for i, call in enumerate(opener.open.call_args_list, start=1):
        url = urlparse(call.args[0].full_url)
        assert url.hostname == "api.github.com"
        assert url.path == "/users/alice/events/public"
        assert parse_qs(url.query) == {"per_page": ["100"], "page": [str(i)]}


@pytest.mark.parametrize("warnings", [0, 1])
@pytest.mark.parametrize("interval", [24, 31 * 24])
def test_unknown_public_evidence_stops_armed_escalation(
    tmp_repo, monkeypatch, fake_github_events, interval, warnings
):
    tmp_repo.commit("owner heartbeat", when=datetime.now(timezone.utc) - timedelta(days=40))
    monkeypatch.setenv("CHECK_PUBLIC_ACTIVITY", "true")
    monkeypatch.setenv("GH_USERNAME", "alice")
    if interval == 24:
        fake_github_events.events = [{}]
    previous_head = tmp_repo.run("rev-parse", "HEAD").stdout
    with pytest.raises(dms.DeadMansSwitchException, match="inconclusive"):
        dms.DeadMansSwitch(interval, warnings, armed=True, manual_dispatch=False).run()
    assert tmp_repo.run("rev-parse", "HEAD").stdout == previous_head


@pytest.mark.parametrize("bad", ["not-json", '"private-value"', "null", "[]", '{"MESSAGE": 3}'])
def test_template_mapping_rejects_malformed_input(monkeypatch, bad):
    monkeypatch.setenv("DMS_TEMPLATE_VALUES", bad)
    with pytest.raises(dms.DeadMansSwitchException, match="JSON object of strings") as caught:
        dms._template_values()
    assert bad not in str(caught.value)


def test_only_explicit_template_values_are_substituted(tmp_path, monkeypatch):
    path = tmp_path / "sample.txt"
    monkeypatch.setenv("MY_PASSWORD", "ambient-password-marker")
    monkeypatch.setenv(
        "DMS_TEMPLATE_VALUES",
        json.dumps({"RECIPIENT": "rcpt@example.com", "MESSAGE": "${MY_PASSWORD}"}),
    )
    monkeypatch.setenv("DMS_TEMPLATE_RECIPIENT", "other@example.com")
    monkeypatch.setenv("DMS_TEMPLATE_LABEL", "permitted")
    monkeypatch.setenv("DMS_TEMPLATE_EMPTY", "")
    make_template(path, to="${RECIPIENT}", subject="${LABEL}", body="${MESSAGE}")
    email = dms.Email.from_txt(path)
    assert (email.to, email.subject, email.body) == (
        "rcpt@example.com",
        "permitted",
        "${MY_PASSWORD}",
    )
    for name in ("MY_PASSWORD", "EMPTY", "VALUES"):
        make_template(path, body="${" + name + "}")
        with pytest.raises(dms.DeadMansSwitchException) as caught:
            dms.Email.from_txt(path)
        assert name in str(caught.value)
        assert "ambient-password-marker" not in str(caught.value)


def test_receipt_key_is_independent_of_smtp_password(monkeypatch):
    monkeypatch.delenv("DMS_DELIVERY_KEY", raising=False)
    monkeypatch.setenv("MY_PASSWORD", "ambient-password-marker")
    assert dms.DeadMansSwitch._delivery_key() is None
    monkeypatch.setenv("DMS_DELIVERY_KEY", "too-short-secret")
    with pytest.raises(dms.DeadMansSwitchException) as caught:
        dms.DeadMansSwitch._delivery_key()
    assert "too-short-secret" not in str(caught.value)
    monkeypatch.setenv("DMS_DELIVERY_KEY", "only-example-for-testing" * 2)
    first = dms.DeadMansSwitch._delivery_key()
    monkeypatch.setenv("MY_PASSWORD", "replacement-password-marker")
    assert first and dms.DeadMansSwitch._delivery_key() == first


_PRIVATE_DETAIL = "private-server-data-marker"


@pytest.mark.parametrize(
    "stage,error",
    [
        ("connect", OSError(_PRIVATE_DETAIL)),
        ("tls", smtplib.SMTPException(_PRIVATE_DETAIL)),
        ("login", smtplib.SMTPAuthenticationError(535, _PRIVATE_DETAIL.encode())),
        ("send", smtplib.SMTPRecipientsRefused({_PRIVATE_DETAIL: (550, b"refused")})),
    ],
)
def test_smtp_failures_keep_provider_details_out_of_public_logs(monkeypatch, capsys, stage, error):
    monkeypatch.setenv("MY_EMAIL", "owner@gmail.com")
    monkeypatch.setenv("MY_PASSWORD", "test-password")
    smtp = Mock()
    target = {
        "connect": smtp,
        "tls": smtp.return_value.starttls,
        "login": smtp.return_value.login,
        "send": smtp.return_value.send_message,
    }[stage]
    target.side_effect = error
    monkeypatch.setattr(smtplib, "SMTP", smtp)
    with pytest.raises(dms.DeadMansSwitchException) as caught, dms.EmailServer() as server:
        server.send_all([dms.Email("rcpt@example.com", "test", "test")])
    output = capsys.readouterr()
    assert (
        _PRIVATE_DETAIL
        not in "".join(traceback.format_exception(caught.value)) + output.out + output.err
    )


@pytest.mark.parametrize("target", ["sender", "recipient", "subject"])
def test_rendered_header_values_are_absent_from_validation_errors(monkeypatch, target):
    bad = _PRIVATE_DETAIL + "\nvalue"
    with pytest.raises(dms.DeadMansSwitchException) as caught:
        if target == "sender":
            monkeypatch.setenv("MY_EMAIL", bad)
            monkeypatch.setenv("MY_PASSWORD", "test-password")
            dms.EmailServer()
        else:
            dms.Email(
                bad if target == "recipient" else "rcpt@example.com",
                bad if target == "subject" else "test",
                "body",
            )
    assert _PRIVATE_DETAIL not in str(caught.value)
