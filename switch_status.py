"""Read the deployed switch's configuration and inspect its scheduled decision."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from dead_mans_switch import (
    BOT_EMAIL, BOT_USERNAME, ActivityInconclusive, DeadMansSwitch,
    DeadMansSwitchException, State, committed_templates,
)
from switch_state import LiveHistory, StateError, branch_pushes, git, latest_owner_heartbeat, owner_login


@dataclass(frozen=True)
class SwitchStatus:
    armed: bool | None
    last_heartbeat: datetime | None
    next_action: str
    scheduler: str
    repository: str | None


_READ_ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, subprocess.SubprocessError,
                StateError, DeadMansSwitchException)
_VARIABLE_NAMES = ("ARMED", "NUMBER_OF_WARNINGS", "HEARTBEAT_INTERVAL", "CHECK_PUBLIC_ACTIVITY",
                   "GH_USERNAME", "BOT_AUTHOR_PATTERNS", "BOT_MESSAGE_PATTERNS")


def _gh(endpoint: str, *args: str) -> str:
    """Issue a GET on github.com. Service errors and credentials stay outside the UI."""
    return subprocess.run(
        ["gh", "api", "--hostname", "github.com", "--method", "GET", endpoint, *args],
        capture_output=True, check=True, text=True, timeout=30,
    ).stdout


def _repository() -> str:
    remote = git("remote", "get-url", "origin").removesuffix(".git")
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                         r"([a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+)", remote, re.I)
    if not match:
        raise StateError("Use a GitHub checkout.")
    return match.group(1)


def _settings(repository: str, owner_type: str) -> dict[str, str]:
    # Only the workflow's non-secret settings leave the CLI. Repository values
    # override inherited organization values, just as they do in Actions.
    select = ('.variables[] | select(.name as $n | ' + json.dumps(_VARIABLE_NAMES)
              + ' | index($n)) | [.name, .value] | @json')
    settings = {}
    endpoints = ["variables"]
    if owner_type == "Organization":
        endpoints.insert(0, "organization-variables")
    for endpoint in endpoints:
        rows = _gh(f"repos/{repository}/actions/{endpoint}?per_page=30", "--paginate", "--jq", select)
        settings.update(json.loads(row) for row in rows.splitlines())
    settings["GITHUB_REPOSITORY"] = repository
    settings["GITHUB_REPOSITORY_OWNER"] = repository.split("/")[0]
    return settings


class CheckoutUnavailable(StateError):
    """Safe, actionable explanation of an incomplete local checkout."""


def _evidence(repository: str, branch: str) -> tuple[str, list[dict]]:
    if git("symbolic-ref", "--short", "HEAD") != branch:
        raise CheckoutUnavailable("Switch to the default branch and update the checkout to verify the next action.")
    if git("rev-parse", "--is-shallow-repository") == "true":
        raise CheckoutUnavailable("Fetch the full Git history with git fetch --unshallow before checking switch status.")
    head = git("rev-parse", "HEAD")
    tip = json.loads(_gh(f"repos/{repository}/branches/{quote(branch, safe='')}"))["commit"]["sha"]
    if tip != head:
        raise CheckoutUnavailable("Update this checkout to the current default-branch tip and refresh the dashboard.")
    pages = json.loads(_gh(f"repos/{repository}/activity?ref={quote('refs/heads/' + branch, safe='')}"
                           "&direction=desc&per_page=100", "--paginate", "--slurp"))
    events = [event for page in pages for event in page]
    return head, events


def _decision(armed: bool, history: LiveHistory, settings: dict[str, str]) -> str:
    interval = float(settings.get("HEARTBEAT_INTERVAL") or 336)
    warnings = int(settings.get("NUMBER_OF_WARNINGS") or 2)
    switch = DeadMansSwitch(interval, warnings, armed, manual_dispatch=False, settings=settings)
    state = switch._get_state(history)
    if state == State.ALREADY_DECLARED_DEAD:
        return "Final delivery is recorded. Future scheduled runs take no further action."
    if state == State.ALIVE:
        assert history.last_signal is not None
        deadline = history.last_signal + timedelta(hours=interval)
        if deadline <= datetime.now(timezone.utc):
            return "Recent public activity keeps the switch alive. Check again on the next scheduled run."
        return f"Wait for a heartbeat until {deadline:%Y-%m-%d %H:%M %Z}. The first scheduled run after that checks again."
    if not committed_templates(history.head, include_symlinks=state == State.DISARMED):
        return "The next run will stop at preflight because there are no committed email templates."
    if state == State.DISARMED:
        return "The next run checks which templates resolve to files and attempts a test email for each to the owner's mailbox."
    if state == State.ISSUE_WARNING:
        return f"The next run will check the mail setup and record warning {history.warnings + 1} of {warnings} in Git."
    if history.lease_time and datetime.now(timezone.utc) - history.lease_time < timedelta(minutes=30):
        return "A delivery claim is active. The next eligible run can resume once its 30-minute lease expires."
    if history.manifest:
        return "The next run will reconcile the existing delivery receipts and attempt any remaining messages."
    return "The next run will attempt final delivery to the configured recipients."


def read_status() -> SwitchStatus:
    """Return a read-only snapshot of the scheduled workflow at the current checkout."""
    try:
        repository = _repository()
        metadata = json.loads(_gh(f"repos/{repository}"))
        owner_type = metadata["owner"]["type"]
        branch = metadata["default_branch"]
    except _READ_ERRORS:
        return SwitchStatus(None, None, "Open a GitHub checkout and verify GitHub CLI access.", "Unknown", None)
    try:
        workflow = json.loads(_gh(f"repos/{repository}/actions/workflows/dms.yaml"))["state"]
        scheduler = {
            "active": "Active", "disabled_fork": "Disabled", "disabled_inactivity": "Disabled",
            "disabled_manually": "Disabled", "deleted": "Disabled",
        }.get(workflow, "Unknown")
    except _READ_ERRORS:
        scheduler = "Unknown"
    armed = None
    heartbeat = None
    settings = {}
    try:
        settings = _settings(repository, owner_type)
        armed = {"true": True, "false": False}[settings.get("ARMED") or "false"]
    except _READ_ERRORS:
        pass
    action = "Check access to the repository's Actions variables and verify the ARMED setting."
    try:
        head, events = _evidence(repository, branch)
        pushes = branch_pushes(branch, head, events)
        owner = None
        if owner_type != "Organization" or settings.get("GH_USERNAME"):
            owner = owner_login(repository, owner_type, settings.get("GH_USERNAME"))
            heartbeat = latest_owner_heartbeat(head, owner, pushes, BOT_USERNAME, BOT_EMAIL)
        if armed is False:
            # Disarmed runs use legacy terminal detection and never resume deliveries,
            # even if the monitored organization member is unspecified.
            action = _decision(False, LiveHistory(head, branch), settings)
        elif armed:
            if owner is None:
                action = "Set the GH_USERNAME Actions variable to verify the monitored organization's owner heartbeat."
            else:
                history = LiveHistory.from_activity(branch, head, owner, events, BOT_USERNAME, BOT_EMAIL)
                action = _decision(True, history, settings)
    except CheckoutUnavailable as exc:
        action = str(exc)
    except ActivityInconclusive:
        action = "Public activity is inconclusive. The switch holds escalation and checks again on its next run."
    except _READ_ERRORS:
        action = ("Verify the default-branch checkout, GitHub access and switch configuration. "
                  "The next action could not be established.")
    if scheduler == "Disabled":
        action = "Scheduled checks are disabled. No scheduled action is pending."
    elif scheduler == "Unknown":
        action = "Scheduling could not be verified. " + action
    return SwitchStatus(armed, heartbeat, action, scheduler, repository)
