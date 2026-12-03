"""Lint-level invariants for the dms.yaml workflow.

The workflow can't be executed inside pytest, but several text-level
invariants matter for correctness and have already regressed once. These
tests catch the obvious cases where a future edit would silently break
shipping behaviour.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest


WORKFLOW_PATH = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "dms.yaml"


@pytest.fixture(scope="module")
def workflow() -> str:
    return WORKFLOW_PATH.read_text(encoding="utf-8")


class TestCheckoutDepth:
    def test_fetch_depth_is_zero(self, workflow: str) -> None:
        """Bug 1's workflow-side fix. Default `fetch-depth: 1` truncates
        warning history and silently undercounts; we need full history."""
        assert re.search(r"fetch-depth:\s*0\b", workflow), (
            "checkout step must set fetch-depth: 0 — see Bug 1 in the review."
        )

    def test_persist_credentials_false(self, workflow: str) -> None:
        """checkout's default-installed token would otherwise linger
        alongside the explicit token we set afterwards."""
        assert re.search(r"persist-credentials:\s*false\b", workflow)


class TestStrictArmedParsing:
    def test_armed_input_is_choice(self, workflow: str) -> None:
        """Free-text `armed` input lets typos silently disarm the switch."""
        assert "type: choice" in workflow
        assert re.search(r"options:\s*\n\s*-\s*'false'\s*\n\s*-\s*'true'", workflow)

    def test_armed_arg_validation(self, workflow: str) -> None:
        """The run step must reject any value that isn't `true`/`false`/``."""
        assert "ARMED value" in workflow
        assert "refusing to run" in workflow


class TestSafeEnvExport:
    def test_only_named_values_exposed(self, workflow):
        assert "toJson(" not in workflow
        assert "DMS_TEMPLATE_VALUES:" in workflow
        assert "git remote set-url" not in workflow
        assert "DMS_GIT_HEADER_FILE:" in workflow


class TestSecretsHandling:
    def test_inputs_routed_through_env_block(self, workflow: str) -> None:
        """Workflow_dispatch inputs must not be interpolated directly into
        shell — they go through an `env:` block and are read as $VARS."""
        # The run step that uses inputs.* must reference them via env
        assert "INPUT_INTERVAL: ${{ inputs.heartbeat_interval }}" in workflow
        assert "INPUT_ARMED: ${{ inputs.armed }}" in workflow
        # And the shell uses the env-mapped names, not raw ${{ inputs.* }}
        # inside `run:` blocks (which would be a command-injection vector).
        assert '${{ inputs.armed }}\n          run:' not in workflow

    def test_git_token_routed_through_env_block(self, workflow: str) -> None:
        assert "GH_TOKEN: ${{ github.token }}" in workflow


class TestConcurrency:
    def test_concurrency_group_is_set(self, workflow: str) -> None:
        """A workflow_dispatch overlapping the daily cron would race on
        warning-commit writes; concurrency:group serialises them."""
        assert re.search(r"concurrency:\s*\n\s*group:\s*\S", workflow)

    def test_cancel_in_progress_false(self, workflow: str) -> None:
        """If a cron run is mid-send, killing it mid-batch is worse than
        letting the manual run queue."""
        assert "cancel-in-progress: false" in workflow


class TestYamlParses:
    def test_workflow_is_valid_yaml(self) -> None:
        """A typo or indentation error would otherwise pass every other
        substring check in this file but fail at workflow-run time in
        production. Parse with yaml.safe_load if available, otherwise
        try `yq`/`python -c "import yaml"`; if neither, skip."""
        try:
            import yaml  # type: ignore[import-untyped]
        except ImportError:
            # PyYAML isn't a stdlib module; fall back to a shell `yq` check
            # if present, otherwise skip rather than installing deps.
            yq = shutil.which("yq")
            if not yq:
                pytest.skip("PyYAML and yq both absent")
            result = subprocess.run(
                [yq, "."], stdin=WORKFLOW_PATH.open("rb"),
                capture_output=True,
            )
            assert result.returncode == 0, result.stderr.decode()
            return
        # Parsing as YAML is enough — if the loader returns a dict-shaped
        # workflow, the structure is also basically sane.
        parsed = yaml.safe_load(WORKFLOW_PATH.read_text())
        assert isinstance(parsed, dict)
        assert "jobs" in parsed
        assert "run-dms" in parsed["jobs"]


class TestJobTimeout:
    def test_job_has_timeout(self, workflow: str) -> None:
        """Default GH Actions timeout is 360 minutes. A hung SMTP could
        burn most of that. 15 minutes is plenty for the real workflow."""
        assert re.search(r"timeout-minutes:\s*\d+", workflow), (
            "run-dms job must set timeout-minutes"
        )


class TestSchedule:
    def test_daily_cron(self, workflow: str) -> None:
        """The script's HEARTBEAT_CHECK_HOUR_FREQUENCY=24 assumes a daily
        run; anything less frequent breaks the warning ladder."""
        assert "0 9 * * *" in workflow or re.search(
            r"cron:\s*['\"]?\s*\d+\s+\d+\s+\*\s+\*\s+\*", workflow
        )


class TestLivenessFeatureWorkflowDefaults:
    """v2.1.0 — public-activity liveness feature is opt-in. The
    workflow-level default for CHECK_PUBLIC_ACTIVITY must be the literal
    string "false" so the feature stays off unless the user explicitly
    sets the repo variable."""

    def test_workflow_defaults_check_public_activity_false(self, workflow):
        assert "vars.CHECK_PUBLIC_ACTIVITY || 'false'" in workflow
        for name in ("GH_USERNAME", "GH_ACTIVITY_TOKEN", "BOT_AUTHOR_PATTERNS", "BOT_MESSAGE_PATTERNS"):
            assert f"{name}:" in workflow
