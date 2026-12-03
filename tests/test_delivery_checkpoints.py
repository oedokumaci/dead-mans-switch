"""Live dispatch against a local bare remote and an in-memory SMTP server."""

from datetime import datetime, timedelta, timezone

import pytest

import switch_state
from dead_mans_switch import DeadMansSwitch, DeadMansSwitchException, EmailServer, State
from tests.conftest import hours_ago


@pytest.fixture
def batch(tmp_repo, emails_dir, template_factory, fake_smtp, no_sleep, monkeypatch):
    monkeypatch.setenv("MY_EMAIL", "sender@gmail.com")
    monkeypatch.setenv("MY_PASSWORD", "test-app-password")
    template_factory("a.txt", to="a@example.org", body="First")
    template_factory("b.txt", to="b@example.org", body="Second")
    tmp_repo.run("add", "emails")
    tmp_repo.commit("Owner heartbeat", when=hours_ago(100))
    return tmp_repo


def run():
    DeadMansSwitch(48, 0, armed=True, manual_dispatch=False).run()


def sync(repo):
    repo.run("merge", "--ff-only", "origin/main")


def expire_claim(monkeypatch):
    source = switch_state.repository_activity

    def older(branch):
        events = source(branch)
        for event in events:
            if event["actor"]["login"] == "github-actions[bot]":
                event["timestamp"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        return events
    monkeypatch.setattr(switch_state, "repository_activity", older)


def test_partial_dispatch_resumes_only_unsent_template(batch, fake_smtp, monkeypatch):
    # These staged and unstaged contents must neither be sent nor published.
    (batch.path / "emails/a.txt").write_text("private staged contents")
    batch.run("add", "emails/a.txt")
    (batch.path / "emails/b.txt").write_text("private unstaged contents")
    (batch.path / "emails/local.txt").write_text("invalid untracked template")
    before = batch.run("status", "--porcelain").stdout
    owner = batch.run("rev-parse", "HEAD").stdout
    send = EmailServer._send
    with monkeypatch.context() as failed:
        def reject_second(server, email):
            if email.to == "b@example.org":
                raise DeadMansSwitchException("SMTP rejected second message")
            send(server, email)
        failed.setattr(EmailServer, "_send", reject_second)
        with pytest.raises(DeadMansSwitchException, match="rejected"):
            run()
    assert [m.to_addr for m in fake_smtp.sent] == ["a@example.org"]
    assert fake_smtp.sent[0].body == "First"
    assert batch.run("rev-parse", "HEAD").stdout == owner
    assert batch.run("status", "--porcelain").stdout == before
    assert batch.run("diff", "--name-only", "HEAD", "origin/main").stdout == ""
    assert batch.run("log", "-1", "--format=%s", "origin/main").stdout.startswith("dms delivery sent ")
    sync(batch)
    with pytest.raises(DeadMansSwitchException, match="lease"):
        run()
    expire_claim(monkeypatch)
    run()
    assert [m.to_addr for m in fake_smtp.sent] == ["a@example.org", "b@example.org"]
    assert batch.run("log", "-1", "--format=%s", "origin/main").stdout.strip() == "passed away"
    sync(batch)
    run()
    assert len(fake_smtp.sent) == 2


def test_all_accepted_but_final_checkpoint_failed(batch, fake_smtp, monkeypatch):
    real_write = switch_state.StateWriter.write
    with monkeypatch.context() as failed:
        def reject_terminal(writer, message, name, email):
            if message == State.PASSED_AWAY:
                raise switch_state.StateError("simulated terminal push failure")
            real_write(writer, message, name, email)
        failed.setattr(switch_state.StateWriter, "write", reject_terminal)
        with pytest.raises(switch_state.StateError, match="terminal"):
            run()
    assert len(fake_smtp.sent) == 2
    sync(batch)
    expire_claim(monkeypatch)
    run()
    assert len(fake_smtp.sent) == 2
    assert batch.run("log", "-1", "--format=%s", "origin/main").stdout.strip() == "passed away"


@pytest.mark.parametrize("configured_key", [False, True])
def test_retry_with_lost_receipt_has_stable_id_and_bound_configuration(
    batch, fake_smtp, monkeypatch, configured_key
):
    if not configured_key:
        monkeypatch.delenv("DMS_DELIVERY_KEY")
    real_write = switch_state.StateWriter.write
    with monkeypatch.context() as failed:
        def lose_receipt(writer, message, name, email):
            if message.startswith("dms delivery sent "):
                raise switch_state.StateError("acceptance checkpoint failed")
            real_write(writer, message, name, email)
        failed.setattr(switch_state.StateWriter, "write", lose_receipt)
        with pytest.raises(switch_state.StateError):
            run()
    old_id = fake_smtp.sent[0].raw["Message-ID"]
    sync(batch)
    expire_claim(monkeypatch)
    monkeypatch.setenv("MY_PASSWORD", "rotated-app-password")
    monkeypatch.setenv("MY_EMAIL", "sender@outlook.com")
    if configured_key:
        with pytest.raises(DeadMansSwitchException, match="configuration changed"):
            run()
        assert len(fake_smtp.sent) == 1
        monkeypatch.setenv("MY_EMAIL", "sender@gmail.com")
    run()
    assert [m.to_addr for m in fake_smtp.sent] == ["a@example.org", "a@example.org", "b@example.org"]
    assert fake_smtp.sent[1].raw["Message-ID"] == old_id


def test_authenticated_owner_push_cancels_the_active_batch(batch, fake_smtp, monkeypatch):
    real_write = switch_state.StateWriter.write
    with monkeypatch.context() as racing:
        def owner_returns(writer, message, name, email):
            real_write(writer, message, name, email)
            if message.startswith("dms delivery sent "):
                sync(batch)
                batch.commit("I am here")
        racing.setattr(switch_state.StateWriter, "write", owner_returns)
        with pytest.raises(switch_state.StateError, match="remote branch changed"):
            run()
    assert len(fake_smtp.sent) == 1
    run()
    assert len(fake_smtp.sent) == 1
    assert batch.run("log", "-1", "--format=%s", "origin/main").stdout.strip() == "I am here"


@pytest.mark.parametrize(("subject", "actor", "expected"), [
    ("passed away", "github-actions[bot]", "terminal"),
    ("passed away", None, "hold"),
    ("dms delivery sent earlier", "github-actions[bot]", "hold"),
    ("passed away", "collaborator", "alive"),
    ("ordinary subject\n\npassed away", "github-actions[bot]", "alive"),
])
def test_checkpoint_on_second_parent_of_default_branch_merge(tmp_repo, monkeypatch, subject, actor, expected):
    tmp_repo.commit("initial")
    base = tmp_repo.run("rev-parse", "HEAD").stdout.strip()
    tree = tmp_repo.run("rev-parse", "HEAD^{tree}").stdout.strip()
    tmp_repo.commit(subject, author_name="dms_bot")
    old = tmp_repo.run("rev-parse", "HEAD").stdout.strip()
    topic = tmp_repo.run("commit-tree", tree, "-p", base, "-m", "topic").stdout.strip()
    merge = tmp_repo.run("commit-tree", tree, "-p", topic, "-p", old, "-m", "merge").stdout.strip()
    tmp_repo.run("merge", "--ff-only", merge)
    tmp_repo.run("push", "origin", "HEAD:main")
    def push(sha, login):
        return {"after": sha, "actor": {"login": login}, "activity_type": "push",
                "ref": "refs/heads/main", "timestamp": datetime.now(timezone.utc).isoformat()}
    events = [push(merge, "owner"), push(base, "owner")]
    if actor:
        events.insert(1, push(old, actor))
    monkeypatch.setattr(switch_state, "repository_activity", lambda branch: events)
    if expected == "hold":
        with pytest.raises(switch_state.StateError, match="outside first-parent"):
            run()
    else:
        state = DeadMansSwitch(48, 0, armed=True, manual_dispatch=False)._get_state()
        assert state == (State.ALREADY_DECLARED_DEAD if expected == "terminal" else State.ALIVE)
