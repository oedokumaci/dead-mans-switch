"""Authenticated GitHub push activity and isolated Git state writes."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


class StateError(Exception):
    """State is unavailable or changed. Stop before taking further action."""


def git(*args: str, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(["git", *args], env=env, capture_output=True, text=True)
    if result.returncode:
        # Remote messages can contain credential-bearing URLs or server responses.
        raise StateError(f"Git {args[0]} failed (exit {result.returncode}).")
    return result.stdout.strip()


def branch_name() -> str:
    return os.environ.get("DMS_BRANCH") or git("symbolic-ref", "--short", "HEAD")


def repository_name() -> str:
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise StateError("Set GITHUB_REPOSITORY to the personal owner/repository.")
    return repo


def monitored_owner(branch: str) -> str:
    repo = repository_name()
    default = os.environ.get("DMS_DEFAULT_BRANCH")
    owner_type = os.environ.get("DMS_OWNER_TYPE")
    if not default or not owner_type:
        raw = subprocess.check_output(["gh", "api", f"repos/{repo}"], text=True)
        metadata = json.loads(raw)
        default, owner_type = metadata["default_branch"], metadata["owner"]["type"]
    if branch != default:
        raise StateError("Armed delivery must use the GitHub default branch.")
    return owner_login(repo, owner_type, os.environ.get("GH_USERNAME"))


def owner_login(repo: str, owner_type: str, username: str | None) -> str:
    if owner_type == "Organization":
        if not username:
            raise StateError("Set GH_USERNAME to the monitored person's GitHub login for an organization repository.")
        return username.lower()
    if owner_type != "User":
        raise StateError("Cannot establish the repository owner identity.")
    return repo.split("/")[0].lower()


def repository_activity(branch: str) -> list[dict]:
    repo = repository_name()
    args = ["gh", "api", "--method", "GET", "--paginate", "--slurp",
            f"repos/{repo}/activity", "-f", f"ref=refs/heads/{branch}", "-f", "direction=desc", "-F", "per_page=100"]
    # In Actions the preceding, credential-scoped step captures the response.
    source = os.environ.get("DMS_ACTIVITY_FILE")
    try:
        raw = Path(source).read_text() if source else subprocess.check_output(args, text=True)
        return [event for page in json.loads(raw) for event in page]
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        raise StateError("Cannot verify repository push activity. Retry after checking GitHub access.") from exc


def _push_time(event: dict) -> datetime:
    timestamp = datetime.fromisoformat(event["timestamp"])
    if timestamp.tzinfo is None:
        raise StateError("GitHub returned an activity timestamp without a time zone.")
    return timestamp


_LOG_FORMAT = "--format=%H%x00%an%x00%ae%x00%s"


def branch_pushes(branch: str, head: str, events: list[dict]) -> dict[str, dict]:
    pushes = {}
    for event in events:
        if event["ref"] == f"refs/heads/{branch}" and event["activity_type"] != "branch_deletion":
            pushes.setdefault(event["after"], event)
    if not pushes or next(iter(pushes)) != head:
        raise StateError("GitHub activity does not yet match the checked-out tip. Retry with a fresh checkout.")
    return pushes


def _first_parent(head: str, bot_name: str, bot_email: str) -> list[tuple[str, str, bool]]:
    records = []
    for line in git("log", "--first-parent", _LOG_FORMAT, head).split("\n"):
        sha, name, email, message = line.split("\0", 3)
        marker = (name, email) == (bot_name, bot_email) and (
            message in ("passed away", "warning issued") or message.startswith("dms delivery ")
        )
        records.append((sha, message, marker))
    return records


def latest_owner_heartbeat(head: str, owner: str, pushes: dict[str, dict],
                           bot_name: str, bot_email: str) -> datetime | None:
    for sha, _, marker in _first_parent(head, bot_name, bot_email):
        event = pushes.get(sha)
        if not marker and event and event["actor"]["login"].lower() == owner:
            return _push_time(event)
    return None


@dataclass
class LiveHistory:
    head: str
    branch: str
    last_signal: datetime | None = None
    warnings: int = 0
    terminal: bool = False
    manifest: str | None = None
    lease_time: datetime | None = None
    delivered: set[str] = field(default_factory=set)

    @classmethod
    def read(cls, bot_name: str, bot_email: str) -> LiveHistory:
        branch = branch_name()
        head = git("rev-parse", "HEAD")
        owner = monitored_owner(branch)
        return cls.from_activity(branch, head, owner, repository_activity(branch), bot_name, bot_email)

    @classmethod
    def from_activity(cls, branch: str, head: str, owner: str, events: list[dict],
                      bot_name: str, bot_email: str) -> LiveHistory:
        """Verify push evidence against the local Git objects at the supplied revision."""
        for event in events:
            if event["ref"] == f"refs/heads/{branch}" and event["activity_type"] in ("force_push", "branch_deletion"):
                # The old tip can contain sent or terminal receipts no longer on this
                # branch. An unavailable old object also makes retries ambiguous.
                abandoned = git("log", "--format=%an%x00%ae%x00%s", event["before"], "--not", head)
                for record in abandoned.splitlines():
                    author, address, subject = record.split("\0", 2)
                    if (author, address) == (bot_name, bot_email) and (
                        subject == "passed away" or subject.startswith("dms delivery ")
                    ):
                        raise StateError("Branch rewrite removed a delivery checkpoint. Reconcile before resuming.")
        pushes = branch_pushes(branch, head, events)
        state = cls(head, branch)
        heartbeat = False
        first_parent = _first_parent(head, bot_name, bot_email)
        mainline = {sha for sha, *_ in first_parent}
        # A normal fast-forward to a merge can put yesterday's default branch
        # on a second parent. Preserve the old permanent sentinel, and hold if
        # a partial session moved off the line whose progress we can order.
        prior = git("log", _LOG_FORMAT, "--grep=^passed away$", "--grep=^dms delivery ", head)
        for line in prior.splitlines():
            sha, name, email, message = line.split("\0", 3)
            if sha not in mainline and (name, email) == (bot_name, bot_email):
                event = pushes.get(sha)
                if event is None or event["actor"]["login"].lower() in (owner, "github-actions[bot]"):
                    if message == "passed away" and event is not None:
                        state.terminal = True
                        return state
                    if message == "passed away" or message.startswith("dms delivery "):
                        raise StateError("A delivery checkpoint is outside first-parent history. Reconcile before resuming.")
        for sha, message, marker in first_parent:
            event = pushes.get(sha)
            if event is None:
                # Missing old evidence must never cause a repeat notification.
                if marker and (message != "warning issued" or not heartbeat):
                    raise StateError("Cannot authenticate an earlier switch checkpoint. Inspect the history before resuming.")
                continue
            actor = event["actor"]["login"].lower()
            timestamp = _push_time(event)
            if marker and actor in (owner, "github-actions[bot]"):
                if message == "passed away":
                    state.terminal = True
                    return state
                if message == "warning issued" and not heartbeat:
                    state.warnings += 1
                    state.last_signal = state.last_signal or timestamp
                elif message.startswith("dms delivery sent "):
                    state.delivered.add(message.removeprefix("dms delivery sent "))
                    state.lease_time = state.lease_time or timestamp
                elif message.startswith("dms delivery claim "):
                    _, _, _, manifest, _nonce = message.split()
                    if state.manifest is None:
                        state.manifest = manifest
                        state.lease_time = state.lease_time or timestamp
            elif actor == owner and not heartbeat:
                heartbeat = True
                state.last_signal = state.last_signal or timestamp
        if not heartbeat:
            raise StateError("No authenticated owner push in the available branch history. Push one heartbeat to enroll.")
        return state


def verify_origin() -> str:
    repo = repository_name().lower()
    allowed = {f"https://github.com/{repo}", f"git@github.com:{repo}", f"ssh://git@github.com/{repo}"}
    fetch = git("remote", "get-url", "--all", "origin").splitlines()
    push = git("remote", "get-url", "--all", "--push", "origin").splitlines()
    for url in fetch + push:
        if url.lower().removesuffix(".git") not in allowed:
            raise StateError("Fetch and push must point to the monitored GitHub repository.")
    return push[0]


class StateWriter:

    """Create empty commits directly from immutable trees. Never touch the index or HEAD."""

    def __init__(self, parent: str, branch: str):
        self.parent = parent
        self.ref = "refs/heads/" + branch
        self.env = os.environ.copy()
        url = verify_origin()
        header_file = os.environ.get("DMS_GIT_HEADER_FILE")
        if header_file:
            repo = os.environ["GITHUB_REPOSITORY"]
            # Use a URL-scoped header only for the specific Git transport calls.
            expected = f"https://github.com/{repo}"
            if url not in (expected, expected + ".git"):
                raise StateError("The GitHub credential is restricted to this repository's HTTPS remote.")
            self.env.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0=f"http.{url}.extraheader",
                            GIT_CONFIG_VALUE_0=Path(header_file).read_text().strip(),
                            GIT_CONFIG_KEY_1="http.followRedirects", GIT_CONFIG_VALUE_1="false")
        self.remote_tip()

    def remote_tip(self) -> str:
        value = git("ls-remote", "--exit-code", "origin", self.ref, env=self.env)
        tip, _ = value.split("\t")
        if tip != self.parent:
            raise StateError("The remote branch changed. Retry with a fresh checkout.")
        return tip

    def write(self, message: str, name: str, email: str) -> None:
        tree = git("rev-parse", self.parent + "^{tree}")
        identity = dict(os.environ, GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email,
                        GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email)
        sha = git("commit-tree", tree, "-p", self.parent, "-m", message, env=identity)
        self.remote_tip()
        # Only a child of self.parent can be published here. The exact lease
        # makes Git atomically compare the old SHA, even if a concurrent rewind
        # would otherwise make this look like a valid fast-forward.
        try:
            git("push", f"--force-with-lease={self.ref}:{self.parent}", "--no-follow-tags",
                "origin", sha + ":" + self.ref, env=self.env)
        except StateError:
            value = git("ls-remote", "--exit-code", "origin", self.ref, env=self.env)
            if value.split("\t")[0] != sha:
                raise
        self.parent = sha
