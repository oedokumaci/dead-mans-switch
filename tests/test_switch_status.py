"""Offline dashboard projections against real Git history and the scheduled state machine."""

import json
import subprocess
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

import dead_mans_switch as runtime
import switch_state
import switch_status as status


@pytest.fixture
def snapshot(tmp_repo, monkeypatch):
    """Use a local repository and read-only GitHub responses. Leave SMTP and delivery forbidden."""
    data = {"settings": {}, "workflow": "active", "owner_type": "User", "organization": {},
            "extra_events": []}
    (tmp_repo.path / "emails/a.txt").write_text("private template payload")
    tmp_repo.run("add", "emails/a.txt")
    monkeypatch.setattr(status, "_repository", lambda: "owner/switch")
    monkeypatch.setattr(runtime, "EmailServer", Mock(side_effect=AssertionError("dashboard attempted SMTP")))
    monkeypatch.setattr(runtime, "StateWriter", Mock(side_effect=AssertionError("dashboard attempted a checkpoint")))

    def fake_api(path, *args):
        if path == "repos/owner/switch":
            return json.dumps({"default_branch": "main", "owner": {"type": data["owner_type"]}})
        if path.endswith("dms.yaml"):
            if data["workflow"] is None:
                raise PermissionError("private diagnostic detail")
            return json.dumps({"state": data["workflow"]})
        if "variables?" in path:
            values = data["organization"] if "organization-variables?" in path else data["settings"]
            if values is None:
                raise PermissionError("private diagnostic detail")
            assert "--paginate" in args and "ARMED" in args[-1] and "MY_PASSWORD" not in args[-1]
            return "\n".join(json.dumps([key, value]) for key, value in values.items())
        if path.endswith("branches/main"):
            return json.dumps({"commit": {"sha": data.get("remote_head") or tmp_repo.run("rev-parse", "HEAD").stdout.strip()}})
        assert "activity?ref=refs%2Fheads%2Fmain" in path and "--paginate" in args
        return json.dumps([switch_state.repository_activity("main"), data["extra_events"]])

    monkeypatch.setattr(status, "_gh", fake_api)
    return tmp_repo, data


def push(repo, subject, age, bot=False):
    instant = (datetime.now(timezone.utc) - age).replace(microsecond=0)
    repo.commit(subject, when=instant, author_name=runtime.BOT_USERNAME if bot else repo.owner_name)
    return instant


def test_read_only_default_uses_settings_of_scheduled_repository(snapshot, monkeypatch):
    repo, _ = snapshot
    moment = push(repo, "owner push", timedelta(hours=5))
    monkeypatch.setenv("ARMED", "true")
    monkeypatch.setenv("GH_ACTIVITY_TOKEN", "local secret never used in presentation")
    before = repo.run("rev-parse", "HEAD").stdout, repo.run("status", "--porcelain").stdout
    current = status.read_status()
    assert current.armed is False and current.last_heartbeat == moment
    assert "owner's mailbox" in current.next_action and current.scheduler == "Active"
    assert before == (repo.run("rev-parse", "HEAD").stdout, repo.run("status", "--porcelain").stdout)
    assert "private template" not in str(current) and "secret" not in str(current)


def test_authenticated_owner_and_ladder_times_are_distinct(snapshot):
    repo, data = snapshot
    owner = push(repo, "owner push", timedelta(days=31))
    warning = push(repo, "warning issued", timedelta(hours=2), bot=True)
    data["settings"] = {"ARMED": "true", "HEARTBEAT_INTERVAL": "24"}
    current = status.read_status()
    assert current.last_heartbeat == owner
    assert (warning + timedelta(hours=24)).strftime("%Y-%m-%d %H:%M") in current.next_action


@pytest.mark.parametrize(("warnings", "last", "age", "expected"), [
    ("2", "warning issued", 50, "record warning 2 of 2 in Git"),
    ("0", "warning issued", 50, "attempt final delivery"),
    ("0", "dms delivery claim digest nonce", 0.1, "lease expires"),
    ("0", "dms delivery claim digest nonce", 35, "existing delivery receipts"),
    ("0", "passed away", 1, "Final delivery is recorded"),
])
def test_scheduled_ladder(snapshot, warnings, last, age, expected):
    repo, data = snapshot
    owner = push(repo, "owner push", timedelta(days=31))
    push(repo, last, timedelta(hours=age), bot=True)
    data["settings"] = {"ARMED": "true", "HEARTBEAT_INTERVAL": "24", "NUMBER_OF_WARNINGS": warnings}
    current = status.read_status()
    assert current.last_heartbeat == owner and expected in current.next_action


@pytest.mark.parametrize(("public", "expected"), [(True, "Recent public activity"), (None, "inconclusive")])
def test_projection_uses_optional_public_activity_decision(snapshot, monkeypatch, public, expected):
    repo, data = snapshot
    push(repo, "owner push", timedelta(days=4))
    data["settings"] = {"ARMED": "true", "HEARTBEAT_INTERVAL": "24", "CHECK_PUBLIC_ACTIVITY": "true"}
    check = Mock(return_value=public)
    monkeypatch.setattr(runtime, "_has_recent_public_activity", check)
    assert expected in status.read_status().next_action
    assert check.call_args.kwargs["username"] == "owner"
    assert check.call_args.kwargs["dms_repo_full_name"] == "owner/switch"
    assert check.call_args.kwargs["token"] is None


def test_heartbeat_remains_verifiable_when_old_objects_are_unavailable(snapshot):
    repo, data = snapshot
    (repo.path / "emails/a.txt").unlink()
    repo.run("add", "-u")
    owner = push(repo, "owner push", timedelta(days=2))
    data["extra_events"] = [{"activity_type": "force_push", "ref": "refs/heads/main", "before": "deadbeef",
                             "after": "legacy", "actor": {"login": "owner"}}]
    assert "no committed email templates" in status.read_status().next_action
    data["settings"] = {"ARMED": "true"}
    current = status.read_status()
    assert current.armed is True and current.last_heartbeat == owner
    assert "could not be established" in current.next_action


def test_unavailable_disabled_and_invalid_config(snapshot):
    repo, data = snapshot
    moment = push(repo, "initial", timedelta(hours=1))
    data["workflow"] = None
    data["settings"] = {"ARMED": "wrong"}
    current = status.read_status()
    assert current.armed is None and current.last_heartbeat == moment
    assert current.scheduler == "Unknown" and "variables" in current.next_action
    data["settings"] = None
    data["workflow"] = "disabled_inactivity"
    current = status.read_status()
    assert current.armed is None and current.scheduler == "Disabled"
    assert "No scheduled action" in current.next_action and "private diagnostic" not in str(current)
    repo.run("switch", "-c", "experiment")
    data["workflow"] = "active"
    data["settings"] = {"ARMED": "true"}
    assert "Switch to the default branch" in status.read_status().next_action


def test_organization_inheritance_and_no_authenticated_owner(snapshot):
    repo, data = snapshot
    push(repo, "a colleague's push", timedelta(days=1))
    data["owner_type"] = "Organization"
    data["organization"] = {"ARMED": "true", "GH_USERNAME": "different-owner"}
    data["settings"] = {"ARMED": "false"}
    current = status.read_status()
    assert current.armed is False and current.last_heartbeat is None
    assert "test email" in current.next_action


@pytest.mark.parametrize("remote", ["https://github.com/Test/Repo.git", "git@github.com:Test/Repo",
                                    "ssh://git@github.com/Test/Repo.git"])
def test_repository_from_remote_and_get_only_transport(monkeypatch, remote):
    monkeypatch.setattr(status, "git", lambda *_: remote)
    assert status._repository() == "Test/Repo"
    result = subprocess.CompletedProcess([], 0, stdout="metadata")
    run = Mock(return_value=result)
    monkeypatch.setattr(status.subprocess, "run", run)
    assert status._gh("repos/Test/Repo") == "metadata"
    assert run.call_args.args[0] == ["gh", "api", "--hostname", "github.com", "--method", "GET", "repos/Test/Repo"]


def test_unrecognized_origin_hides_sensitive_text(monkeypatch):
    monkeypatch.setattr(status, "git", lambda *_: "https://private-token@github.com/test/repo")
    current = status.read_status()
    assert current.armed is None and current.repository is None and "private-token" not in str(current)


def test_stale_checkout_and_lagging_activity_cannot_predict_delivery(snapshot):
    repo, data = snapshot
    push(repo, "owner push", timedelta(days=4))
    data["remote_head"] = "different-tip"
    current = status.read_status()
    assert current.last_heartbeat is None and "Update this checkout" in current.next_action


def test_shallow_checkout_cannot_hide_a_prior_terminal_marker(snapshot, tmp_path_factory, monkeypatch):
    repo, _ = snapshot
    push(repo, "passed away", timedelta(days=6), bot=True)
    push(repo, "later owner push", timedelta(days=4))
    shallow = tmp_path_factory.mktemp("shallow") / "switch"
    subprocess.run(["git", "clone", "--depth=1", repo.path.as_uri(), str(shallow)], capture_output=True, check=True)
    monkeypatch.chdir(shallow)
    current = status.read_status()
    assert current.last_heartbeat is None and "git fetch --unshallow" in current.next_action


def test_disarmed_organization_can_preview_without_a_monitored_person(snapshot):
    repo, data = snapshot
    push(repo, "owner push", timedelta(days=1))
    data["owner_type"] = "Organization"
    current = status.read_status()
    assert current.armed is False and current.last_heartbeat is None
    assert "test email" in current.next_action
    data["settings"] = {"ARMED": "true"}
    assert "Set the GH_USERNAME" in status.read_status().next_action


def test_disarmed_symlink_template_is_conditional_and_armed_mode_ignores_it(snapshot):
    repo, data = snapshot
    template = repo.path / "emails/a.txt"
    template.unlink()
    secret_path = repo.path / "private-document"
    secret_path.write_text("sensitive content outside Git")
    template.symlink_to(secret_path)
    repo.run("add", "emails/a.txt")
    push(repo, "owner push", timedelta(days=4))
    current = status.read_status()
    assert "resolve to files" in current.next_action and "sensitive content" not in repr(current)
    data["settings"] = {"ARMED": "true", "HEARTBEAT_INTERVAL": "24", "NUMBER_OF_WARNINGS": "0"}
    assert "no committed email templates" in status.read_status().next_action


def test_unknown_workflow_and_malformed_actor_give_no_confident_action(snapshot, monkeypatch):
    repo, data = snapshot
    push(repo, "owner push", timedelta(hours=4))
    data["workflow"] = "unknown"
    events = switch_state.repository_activity("main")
    events[0]["actor"]["login"] = None
    monkeypatch.setattr(switch_state, "repository_activity", lambda _: events)
    current = status.read_status()
    assert current.scheduler == "Unknown" and current.last_heartbeat is None
    assert "could not be established" in current.next_action
