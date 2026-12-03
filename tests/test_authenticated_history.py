"""Authenticated branch evidence and isolated delivery checkpoint writes."""

import json
import subprocess
from datetime import datetime
from unittest.mock import Mock

import pytest

import switch_state as state
from dead_mans_switch import BOT_EMAIL, BOT_USERNAME


STAMP = "2026-01-03T11:00:00+00:00"


def event(sha, actor="owner", stamp=STAMP, **fields):
    return {"actor": {"login": actor}, "ref": "refs/heads/main", "activity_type": "push",
            "after": sha, "timestamp": stamp, **fields}


def history(monkeypatch, events):
    monkeypatch.setattr(state, "repository_activity", lambda branch: events)
    return state.LiveHistory.read(BOT_USERNAME, BOT_EMAIL)


def commit(repo, subject, *, bot=False):
    repo.commit(subject, author_name=BOT_USERNAME if bot else "arbitrary git author")
    return repo.run("rev-parse", "HEAD").stdout.strip()


def test_activity_uses_paged_default_branch_query(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "Owner/Switch")
    fetch = Mock(return_value=json.dumps([[event("new")], [], [event("old")]]))
    monkeypatch.setattr(state.subprocess, "check_output", fetch)
    assert state.repository_activity("release/stable") == [event("new"), event("old")]
    fetch.assert_called_once_with([
        "gh", "api", "--method", "GET", "--paginate", "--slurp", "repos/Owner/Switch/activity",
        "-f", "ref=refs/heads/release/stable", "-f", "direction=desc", "-F", "per_page=100",
    ], text=True)


def test_activity_uses_scoped_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/switch")
    snapshot = tmp_path / "activity.json"
    monkeypatch.setenv("DMS_ACTIVITY_FILE", str(snapshot))
    fetch = Mock(side_effect=AssertionError("unexpected API call"))
    monkeypatch.setattr(state.subprocess, "check_output", fetch)
    with pytest.raises(state.StateError, match="verify repository push activity"):
        state.repository_activity("main")
    snapshot.write_text(json.dumps([[event("main-tip")]]))
    assert state.repository_activity("main") == [event("main-tip")]
    snapshot.write_text("unfinished response")
    with pytest.raises(state.StateError, match="verify repository push activity"):
        state.repository_activity("main")
    fetch.assert_not_called()


def test_git_and_api_errors_redact_output(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/switch")
    error = subprocess.CalledProcessError(1, ["gh"], stderr="private service response")
    monkeypatch.setattr(state.subprocess, "check_output", Mock(side_effect=error))
    with pytest.raises(state.StateError, match="verify repository push activity") as caught:
        state.repository_activity("main")
    assert "private" not in str(caught.value)
    result = subprocess.CompletedProcess(["git"], 17, "private stdout", "private stderr")
    monkeypatch.setattr(state.subprocess, "run", Mock(return_value=result))
    with pytest.raises(state.StateError) as caught:
        state.git("ls-remote", "private-remote")
    assert str(caught.value) == "Git ls-remote failed (exit 17)."


@pytest.mark.parametrize("repo", ["", "owner", "owner/sub/repo", "../private repo"])
def test_invalid_repository_stops_before_api_call(monkeypatch, repo):
    monkeypatch.setenv("GITHUB_REPOSITORY", repo)
    monkeypatch.setattr(state.subprocess, "check_output", Mock(side_effect=AssertionError))
    with pytest.raises(state.StateError, match="GITHUB_REPOSITORY"):
        state.repository_activity("main")


def test_branch_and_owner_use_repository_metadata(tmp_repo, monkeypatch):
    assert state.branch_name() == "main"
    monkeypatch.setenv("DMS_BRANCH", "release/stable")
    assert state.branch_name() == "release/stable"
    monkeypatch.setenv("GITHUB_REPOSITORY", "Owner/Switch")
    monkeypatch.delenv("DMS_DEFAULT_BRANCH")
    fetch = Mock(return_value=json.dumps({"default_branch": "release/stable", "owner": {"type": "User"}}))
    monkeypatch.setattr(state.subprocess, "check_output", fetch)
    assert state.monitored_owner("release/stable") == "owner"
    fetch.assert_called_once_with(["gh", "api", "repos/Owner/Switch"], text=True)
    with pytest.raises(state.StateError, match="default branch"):
        state.monitored_owner("main")


def test_organization_requires_explicit_person(tmp_repo, monkeypatch):
    monkeypatch.setenv("DMS_OWNER_TYPE", "Organization")
    with pytest.raises(state.StateError, match="GH_USERNAME"):
        state.monitored_owner("main")
    monkeypatch.setenv("GH_USERNAME", "SpecificPerson")
    assert state.monitored_owner("main") == "specificperson"
    monkeypatch.setenv("DMS_OWNER_TYPE", "Unknown")
    with pytest.raises(state.StateError, match="owner identity"):
        state.monitored_owner("main")


def test_claims_receipts_warnings_and_owner_epochs(tmp_repo, monkeypatch):
    older_warning = commit(tmp_repo, "warning issued", bot=True)
    commit(tmp_repo, "warning issued", bot=True)  # Its push predates retained evidence.
    owner = commit(tmp_repo, "owner heartbeat")
    first_claim = commit(tmp_repo, "dms delivery claim manifest-1 nonce-1", bot=True)
    receipt = commit(tmp_repo, "dms delivery sent recipient-id", bot=True)
    second_claim = commit(tmp_repo, "dms delivery claim manifest-2 nonce-2", bot=True)
    warning = commit(tmp_repo, "warning issued", bot=True)
    forged = commit(tmp_repo, "passed away", bot=True)
    ignored = commit(tmp_repo, "dms delivery housekeeping", bot=True)
    stamp_claim = "2026-02-01T04:30:00+00:00"
    stamp_warning = "2026-02-01T07:15:00+00:00"
    events = [event("unrelated", ref="refs/heads/other"), event(ignored, "github-actions[bot]"),
              event(forged, "collaborator"), event(warning, "github-actions[bot]", stamp_warning),
              event(second_claim, "Owner", stamp_claim), event(receipt, "github-actions[bot]"),
              event(first_claim, "github-actions[bot]"), event(owner, "OWNER"),
              event(older_warning, "github-actions[bot]")]
    result = history(monkeypatch, events)
    assert result.head == ignored and result.branch == "main"
    assert result.last_signal == datetime.fromisoformat(stamp_warning)
    assert result.warnings == 1 and not result.terminal
    assert result.manifest == "manifest-2" and result.lease_time == datetime.fromisoformat(stamp_claim)
    assert result.delivered == {"recipient-id"}


def test_terminal_requires_authenticated_marker(tmp_repo, monkeypatch):
    head = commit(tmp_repo, "passed away", bot=True)
    assert history(monkeypatch, [event(head, "github-actions[bot]")]).terminal


def test_owner_uses_push_time_regardless_of_git_author_and_commit_date(tmp_repo, monkeypatch):
    tmp_repo.commit("ordinary push", author_name="unrelated", when=datetime.fromisoformat("2001-01-01T00:00:00Z"))
    head = state.git("rev-parse", "HEAD")
    stamp = "2026-04-02T08:13:45+02:00"
    result = history(monkeypatch, [event(head, "OwNeR", stamp), event(head, "collaborator")])
    assert result.last_signal == datetime.fromisoformat(stamp)
    assert result.warnings == 0


@pytest.mark.parametrize("events", [[], [event("stale")], [event("head", ref="refs/heads/dev")]])
def test_missing_or_stale_branch_evidence_stops(tmp_repo_with_initial_commit, monkeypatch, events):
    with pytest.raises(state.StateError, match="match the checked-out tip"):
        history(monkeypatch, events)


def test_git_author_alone_cannot_signal_or_enroll(tmp_repo_with_initial_commit, monkeypatch):
    head = state.git("rev-parse", "HEAD")
    with pytest.raises(state.StateError, match="No authenticated owner push"):
        history(monkeypatch, [event(head, "another-person")])
    with pytest.raises(state.StateError, match="without a time zone"):
        history(monkeypatch, [event(head, stamp="2026-01-01T00:00:00")])


@pytest.mark.parametrize("subject, newer_actor", [
    ("dms delivery sent recipient-id", "owner"), ("passed away", "owner"), ("warning issued", "other"),
])
def test_unverified_earlier_checkpoint_holds(tmp_repo, monkeypatch, subject, newer_actor):
    commit(tmp_repo, subject, bot=True)
    head = commit(tmp_repo, "newer work")
    with pytest.raises(state.StateError, match="authenticate an earlier switch checkpoint"):
        history(monkeypatch, [event(head, newer_actor)])


def test_missing_ordinary_push_does_not_override_authentic_owner(tmp_repo, monkeypatch):
    commit(tmp_repo, "oldest")
    commit(tmp_repo, "intermediate")
    head = commit(tmp_repo, "owner heartbeat")
    assert history(monkeypatch, [event(head)]).last_signal == datetime.fromisoformat(STAMP)


@pytest.mark.parametrize("operation, subject, bot, hold", [
    ("branch_deletion", "passed away", True, True),
    ("force_push", "dms delivery sent recipient-id", True, True),
    ("force_push", "warning issued", True, False),
    ("branch_deletion", "ordinary work", False, False),
])
def test_discarded_history_checks_receipts(tmp_repo, monkeypatch, operation, subject, bot, hold):
    base = commit(tmp_repo, "common parent")
    discarded = commit(tmp_repo, subject, bot=bot)
    # The temporary commit is still locally available, like a fetched discarded tip.
    tmp_repo.run("reset", "--hard", base)
    tmp_repo.run("commit", "--allow-empty", "-m", "restored branch")
    head = state.git("rev-parse", "HEAD")
    rewritten = event(head, before=discarded, activity_type=operation)
    records = [rewritten, event(base)] if operation == "force_push" else [event(head), rewritten, event(base)]
    if hold:
        with pytest.raises(state.StateError, match="removed a delivery checkpoint"):
            history(monkeypatch, records)
    else:
        assert history(monkeypatch, records).last_signal == datetime.fromisoformat(STAMP)


def test_unavailable_discarded_tip_holds(tmp_repo_with_initial_commit, monkeypatch):
    head = state.git("rev-parse", "HEAD")
    with pytest.raises(state.StateError, match="Git log failed"):
        history(monkeypatch, [event(head, activity_type="force_push", before="0" * 40)])


def test_writer_chains_empty_commits_preserving_worktree_and_index(tmp_repo_with_initial_commit):
    repo = tmp_repo_with_initial_commit
    head = state.git("rev-parse", "HEAD")
    tree = state.git("rev-parse", "HEAD^{tree}")
    repo.run("config", "push.followTags", "true")
    repo.run("tag", "--annotate", "local-draft", "-m", "private draft")
    path = repo.path / "emails" / "draft.txt"
    path.write_text("staged draft")
    repo.run("add", "emails/draft.txt")
    index_tree = state.git("write-tree")
    path.write_text("working draft")
    writer = state.StateWriter(head, "main")
    writer.write("dms delivery claim manifest lease", BOT_USERNAME, BOT_EMAIL)
    claim = writer.parent
    writer.write("dms delivery sent recipient-id", BOT_USERNAME, BOT_EMAIL)
    assert writer.remote_tip() == writer.parent
    assert state.git("rev-parse", claim + "^") == head
    assert state.git("rev-parse", writer.parent + "^") == claim
    for sha in [claim, writer.parent]:
        assert state.git("rev-parse", sha + "^{tree}") == tree
        assert state.git("show", "-s", "--format=%an,%ae,%cn,%ce", sha) == ",".join([BOT_USERNAME, BOT_EMAIL] * 2)
    assert state.git("rev-parse", "HEAD") == head
    assert state.git("write-tree") == index_tree
    assert path.read_text() == "working draft"
    assert state.git("ls-remote", "--tags", "origin") == ""


def test_changed_remote_blocks_state_write(tmp_repo_with_initial_commit):
    repo = tmp_repo_with_initial_commit
    head = state.git("rev-parse", "HEAD")
    writer = state.StateWriter(head, "main")
    replacement = commit(repo, "intervening push")
    with pytest.raises(state.StateError, match="remote branch changed"):
        writer.write("warning issued", BOT_USERNAME, BOT_EMAIL)
    assert writer.parent == head
    assert state.git("ls-remote", "origin", "refs/heads/main").split()[0] == replacement
    with pytest.raises(state.StateError, match="remote branch changed"):
        state.StateWriter(head, "main")
    with pytest.raises(state.StateError, match="Git ls-remote failed"):
        state.StateWriter(head, "missing-branch")


@pytest.mark.parametrize("lost_ack", [False, True])
def test_writer_reconciles_ambiguous_push(tmp_repo_with_initial_commit, monkeypatch, lost_ack):
    repo = tmp_repo_with_initial_commit
    git = state.git
    head = git("rev-parse", "HEAD")
    writer = state.StateWriter(head, "main")
    competing = git("commit-tree", head + "^{tree}", "-p", head, "-m", "concurrent owner push")

    def transport(*args, env=None):
        if args[0] == "push":
            if lost_ack:
                git(*args, env=env)
                raise state.StateError("Git push failed (lost response)")
            # The competing write lands after the writer's remote-tip comparison.
            repo.run("push", "origin", competing + ":refs/heads/main")
        return git(*args, env=env)

    monkeypatch.setattr(state, "git", transport)
    if lost_ack:
        writer.write("warning issued", BOT_USERNAME, BOT_EMAIL)
        assert writer.parent != head and writer.remote_tip() == writer.parent
        assert git("show", "-s", "--format=%s", writer.parent) == "warning issued"
    else:
        with pytest.raises(state.StateError, match="Git push failed"):
            writer.write("warning issued", BOT_USERNAME, BOT_EMAIL)
        assert writer.parent == head
        assert git("ls-remote", "origin", "refs/heads/main").split()[0] == competing


@pytest.mark.parametrize("fetch,push,permitted", [
    ("https://github.com/Owner/Switch.git", "ssh://git@github.com/owner/switch.git", True),
    ("git@github.com:Owner/Switch", "https://github.com/owner/switch", True),
    ("https://github.com/different/switch", "https://github.com/owner/switch", False),
    ("https://github.com/owner/switch", "https://github.com/owner/elsewhere", False),
])
def test_effective_fetch_and_push_identity(tmp_path, monkeypatch, fetch, push, permitted):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "Owner/Switch")
    state.git("init", "-b", "main")
    state.git("remote", "add", "origin", fetch)
    state.git("remote", "set-url", "--push", "origin", push)
    if permitted:
        assert state.verify_origin() == push
    else:
        with pytest.raises(state.StateError, match="monitored GitHub repository"):
            state.verify_origin()


def test_header_is_bound_to_matching_https_transport(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/switch")
    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)
    header = tmp_path / "header"
    header.write_text("X-Test-Header: test fixture\n")
    monkeypatch.setenv("DMS_GIT_HEADER_FILE", str(header))
    url = "https://github.com/owner/switch.git"
    monkeypatch.setattr(state, "verify_origin", lambda: url)
    calls = []

    def transport(*args, env=None):
        calls.append((args, env))
        if args[0] == "ls-remote":
            return "original\trefs/heads/main"
        return {"rev-parse": "tree", "commit-tree": "checkpoint", "push": ""}[args[0]]

    monkeypatch.setattr(state, "git", transport)
    writer = state.StateWriter("original", "main")
    writer.write("warning issued", BOT_USERNAME, BOT_EMAIL)
    assert writer.parent == "checkpoint"
    assert [args[0] for args, _ in calls] == ["ls-remote", "rev-parse", "commit-tree", "ls-remote", "push"]
    for args, env in calls:
        if args[0] in ("ls-remote", "push"):
            assert env["GIT_CONFIG_COUNT"] == "2"
            assert env["GIT_CONFIG_KEY_0"] == f"http.{url}.extraheader"
            assert env["GIT_CONFIG_VALUE_0"] == "X-Test-Header: test fixture"
            assert env["GIT_CONFIG_KEY_1"] == "http.followRedirects"
            assert env["GIT_CONFIG_VALUE_1"] == "false"
        else:
            assert "GIT_CONFIG_COUNT" not in (env or {})
    monkeypatch.setattr(state, "verify_origin", lambda: "git@github.com:owner/switch.git")
    with pytest.raises(state.StateError, match="restricted to this repository's HTTPS remote"):
        state.StateWriter("original", "main")
    assert len(calls) == 5


@pytest.mark.parametrize("setting", ["url", "pushurl"])
def test_additional_remote_destinations_are_checked(tmp_path, monkeypatch, setting):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/switch")
    state.git("init", "-b", "main")
    expected = "https://github.com/owner/switch"
    state.git("remote", "add", "origin", expected)
    state.git("config", "remote.origin.pushurl", expected)
    state.git("config", "--add", f"remote.origin.{setting}", "https://github.com/other/switch")
    with pytest.raises(state.StateError, match="monitored GitHub repository"):
        state.verify_origin()


def test_writer_rejects_rewind_between_tip_check_and_push(tmp_repo_with_initial_commit, monkeypatch):
    repo = tmp_repo_with_initial_commit
    git = state.git
    earlier = git("rev-parse", "HEAD")
    expected = commit(repo, "expected parent")
    writer = state.StateWriter(expected, "main")

    def rewind_before_push(*args, env=None):
        if args[0] == "push":
            repo.run("--git-dir", repo.remote_url, "update-ref", "refs/heads/main", earlier, expected)
        return git(*args, env=env)

    monkeypatch.setattr(state, "git", rewind_before_push)
    with pytest.raises(state.StateError, match="Git push failed"):
        writer.write("warning issued", BOT_USERNAME, BOT_EMAIL)
    assert writer.parent == expected
    assert git("ls-remote", "origin", "refs/heads/main").split()[0] == earlier


def test_latest_receipt_extends_current_delivery_lease(tmp_repo, monkeypatch):
    owner = commit(tmp_repo, "owner heartbeat")
    claim = commit(tmp_repo, "dms delivery claim manifest run-id", bot=True)
    first = commit(tmp_repo, "dms delivery sent first", bot=True)
    latest = commit(tmp_repo, "dms delivery sent second", bot=True)
    recent = "2026-01-03T11:25:00+00:00"
    result = history(monkeypatch, [event(latest, "github-actions[bot]", recent),
                                   event(first, "github-actions[bot]"),
                                   event(claim, "github-actions[bot]"), event(owner)])
    assert result.manifest == "manifest"
    assert result.lease_time == datetime.fromisoformat(recent)
    assert result.delivered == {"first", "second"}
