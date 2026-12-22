"""Run the script of the GitHub Action, with a fake CLI that records its arguments."""

import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from pretty_release_notes.main import app
from tests.test_failed_summaries import FakeGitHub

SCRIPT = Path(__file__).parent.parent / "action.sh"

# action.yml always sets all variables. An input that the user does not set is empty.
REQUIRED = {"LLM_API_KEY": "llm-key", "GH_TOKEN": "gh-token", "REPOSITORY": "owner/repo", "TAG": "v1.0.0"}
OPTIONAL = {"PREVIOUS_TAG": "", "MODEL": "", "PROMPT_PRESET": "", "CONFIG_PATH": ""}


@pytest.fixture
def run_action(tmp_path: Path):
	cli = tmp_path / "pretty-release-notes" / "bin" / "pretty-release-notes"
	cli.parent.mkdir(parents=True)
	cli.write_text("#!/usr/bin/env bash\nprintf '%s\\n' \"$@\"\n")
	cli.chmod(0o755)

	def run(**inputs: str) -> subprocess.CompletedProcess[str]:
		env = {"PATH": os.environ["PATH"], "RUNNER_TEMP": str(tmp_path), **REQUIRED, **OPTIONAL, **inputs}
		return subprocess.run(["bash", SCRIPT], env=env, capture_output=True, text=True)

	return run


def test_empty_inputs_are_not_passed(run_action):
	result = run_action()

	assert result.returncode == 0, result.stderr
	assert result.stdout.splitlines() == ["generate", "--yes", "--no-database", "--", "owner/repo", "v1.0.0"]


def test_cli_accepts_the_arguments_for_all_inputs(run_action, tmp_path, monkeypatch):
	config_path = tmp_path / "my config.toml"
	config_path.write_text("[filters]\nexclude_change_types = []\n")
	result = run_action(
		PREVIOUS_TAG="v0.9.0",
		MODEL="anthropic:some-model",
		PROMPT_PRESET="frappe",
		CONFIG_PATH=str(config_path),
	)
	monkeypatch.setenv("GH_TOKEN", "gh-token")
	monkeypatch.setenv("LLM_API_KEY", "llm-key")
	github = FakeGitHub({1: "chore: first"})

	with (
		patch("pretty_release_notes.generator.GitHubClient", return_value=github),
		patch("pretty_release_notes.generator.get_chat_response", return_value="Some summary") as llm,
		patch.object(github, "generate_release_notes", wraps=github.generate_release_notes) as generate_notes,
	):
		cli_result = CliRunner().invoke(app, result.stdout.splitlines())

	assert cli_result.exit_code == 0, cli_result.output
	assert "Some summary" in github.published[0]
	assert generate_notes.call_args.args[1:] == ("v1.0.0", "v0.9.0")
	assert llm.call_args.kwargs["model"] == "anthropic:some-model"
	assert "DocType" in llm.call_args.kwargs["content"]


@pytest.mark.parametrize(("name", "message"), [("TAG", "No release tag"), ("LLM_API_KEY", "'llm-api-key' is empty")])
def test_missing_input_is_an_error(run_action, name, message):
	result = run_action(**{name: ""})

	assert result.returncode == 1
	assert result.stdout.startswith("::error::")
	assert message in result.stdout
