"""Tests for the Commit dataclass and its git operations."""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from dead_mans_switch import BOT_EMAIL, BOT_USERNAME, Commit, DeadMansSwitchException
from tests.conftest import GitRepo, hours_ago


class TestCommitDataclass:
    def test_fields(self) -> None:
        when = datetime.now(timezone.utc)
        c = Commit(message="hi", user="alice", email="alice@e.com", timestamp=when)
        assert c.message == "hi"
        assert c.user == "alice"
        assert c.email == "alice@e.com"
        assert c.timestamp is when

    def test_equality(self) -> None:
        when = datetime.now(timezone.utc)
        assert (
            Commit("m", "u", "u@e.com", when)
            == Commit("m", "u", "u@e.com", when)
        )


class TestHoursSince:
    def test_recent_commit_has_small_value(self) -> None:
        c = Commit("m", "u", "u@e.com", datetime.now(timezone.utc))
        assert c.hours_since < 0.1

    def test_2_5_hours_ago(self) -> None:
        c = Commit("m", "u", "u@e.com", hours_ago(2.5))
        assert 2.4 < c.hours_since < 2.6

    def test_negative_when_future(self) -> None:
        c = Commit("m", "u", "u@e.com", hours_ago(-1))
        assert c.hours_since < 0


class TestFromLastCommit:
    def test_returns_latest_commit(self, tmp_repo: GitRepo) -> None:
        tmp_repo.commit("first commit")
        c = Commit.from_last_commit()
        assert c.message == "first commit"
        assert c.user == tmp_repo.owner_name
        assert c.timestamp.tzinfo is not None

    def test_returns_utc_timezone(self, tmp_repo: GitRepo) -> None:
        tmp_repo.commit("a")
        c = Commit.from_last_commit()
        # %cI gives local timezone; from_last_commit converts to UTC.
        assert c.timestamp.utcoffset().total_seconds() == 0

    def test_skip_returns_older_commit(self, tmp_repo: GitRepo) -> None:
        tmp_repo.commit("first")
        tmp_repo.commit("second")
        tmp_repo.commit("third")
        assert Commit.from_last_commit(0).message == "third"
        assert Commit.from_last_commit(1).message == "second"
        assert Commit.from_last_commit(2).message == "first"

    def test_raises_when_no_commits(self, tmp_repo: GitRepo) -> None:
        # Empty repo: git log exits non-zero. The exact error string depends
        # on the git version, so accept either "git log failed" (CalledProcessError
        # path) or "No commit at skip" (empty-stdout path).
        with pytest.raises(
            DeadMansSwitchException, match="git log failed|No commit at skip"
        ):
            Commit.from_last_commit()

    def test_raises_outside_git_repo(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        with pytest.raises(DeadMansSwitchException):
            Commit.from_last_commit()


class TestIsByDmsBot:
    def test_true_for_bot_user_and_email(self) -> None:
        c = Commit("m", BOT_USERNAME, BOT_EMAIL, datetime.now(timezone.utc))
        assert c.is_by_dms_bot() is True

    def test_false_for_anyone_else(self) -> None:
        # Name matches but email differs (the round-7 spoofing-defense case)
        c = Commit("m", BOT_USERNAME, "evil@elsewhere.com", datetime.now(timezone.utc))
        assert c.is_by_dms_bot() is False
        # Email matches but name differs (also rejected)
        c = Commit("m", "impostor", BOT_EMAIL, datetime.now(timezone.utc))
        assert c.is_by_dms_bot() is False
        # Neither matches
        for name in ("Onurcan Edokumaci", "oedokumaci", "random", ""):
            c = Commit("m", name, "x@y.com", datetime.now(timezone.utc))
            assert c.is_by_dms_bot() is False
