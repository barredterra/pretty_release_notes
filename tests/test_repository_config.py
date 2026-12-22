"""Maintainers define the format in a file in their repository. Run the CLI and the library with such files."""

from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest
from requests import HTTPError
from typer.testing import CliRunner

from pretty_release_notes import (
	ProgressEvent,
	ProgressReporter,
	ReleaseNotesBuilder,
	ReleaseNotesClient,
	RepositoryConfigError,
)
from pretty_release_notes.core.config_loader import TomlConfigLoader
from pretty_release_notes.main import app

from .test_failed_summaries import FakeGitHub, FakeLLM

runner = CliRunner()

AREAS = 'grouping.area_headings = { stock = "Warehouse" }\n'


@pytest.fixture
def github() -> Iterator[FakeGitHub]:
	fake = FakeGitHub({1: "fix(stock): first", 2: "chore: second"})
	with (
		patch("pretty_release_notes.poll.GitHubClient", return_value=fake),
		patch("pretty_release_notes.generator.GitHubClient", return_value=fake),
	):
		yield fake


@pytest.fixture
def llm() -> Iterator[FakeLLM]:
	fake = FakeLLM()
	with patch("pretty_release_notes.generator.get_chat_response", fake):
		yield fake


@pytest.fixture
def config_file(tmp_path: Path) -> Iterator[Path]:
	path = tmp_path / "config.toml"
	_write_config(path)
	with (
		patch("pretty_release_notes.poll.STATE_DIR", tmp_path),
		patch("pretty_release_notes.poll.STATE_FILE", tmp_path / "state.json"),
	):
		yield path


def _write_config(path: Path, format_settings: str = "") -> None:
	"""Write the config of the operator. The format settings are top-level keys, like `filters.exclude_authors`."""
	path.write_text(
		f"""
{format_settings}
github.token = "gh-token"
llm.api_key = "llm-key"
database.enabled = false
poll.repos = ["owner/first", "owner/second"]
"""
	)


def _run(command: str, config_file: Path, *args: str):
	return runner.invoke(app, [command, "--config-path", str(config_file), *args])


def _publish(github: FakeGitHub, config_file: Path, *args: str) -> str:
	result = _run("generate", config_file, "owner/repo", "v1.0.0", "--yes", *args)
	assert result.exit_code == 0, result.output
	return github.published[-1]


@pytest.mark.parametrize(
	("operator", "maintainer", "args", "expected"),
	[
		('prompt_preset = "frappe"', "", [], "DocType"),
		('prompt_preset = "frappe"', "force_use_commits = false", [], "DocType"),
		('prompt_preset = "frappe"', 'prompt = "Maintainer"', [], "Maintainer"),
		('prompt_path = "PROMPT_FILE"', 'prompt = "Maintainer"', [], "Maintainer"),
		('prompt_path = "PROMPT_FILE"', 'prompt_preset = "frappe"', [], "DocType"),
		("", 'prompt = "Maintainer"', ["--prompt-preset", "frappe"], "DocType"),
		("", 'prompt = "Maintainer"', ["--prompt-path", "PROMPT_FILE"], "Prompt from file"),
		("", 'prompt_preset = "frappe"', ["--prompt-path", "PROMPT_FILE"], "Prompt from file"),
	],
)
@pytest.mark.parametrize("command", ["generate", "preview"])
def test_prompt_precedence(github, llm, config_file, tmp_path, command, operator, maintainer, args, expected):
	prompt_file = tmp_path / "prompt.txt"
	prompt_file.write_text("Prompt from file")
	_write_config(config_file, operator.replace("PROMPT_FILE", str(prompt_file)))
	github.config_files["owner/repo"] = maintainer.encode()
	args = [arg.replace("PROMPT_FILE", str(prompt_file)) for arg in args]

	target = {"generate": ["owner/repo", "v1.0.0", "--yes"], "preview": ["owner/repo", "1"]}[command]
	result = _run(command, config_file, *target, *args)

	assert result.exit_code == 0, result.output
	assert [expected in prompt for prompt in llm.prompts] == [True]


def test_prompt_text_of_library_does_not_win(github, llm, config_file):
	config = TomlConfigLoader(config_file).load()
	config.prompt = "Operator"
	github.config_files["owner/repo"] = b'prompt = "Maintainer"'

	ReleaseNotesClient(config).generate_release_notes("owner", "repo", "v1.0.0")

	assert llm.prompts[0].startswith("Maintainer")


BY_TYPE, BY_AREA, FLAT = "## Bug Fixes", "## Warehouse", "## What's Changed"


@pytest.mark.parametrize(
	("operator", "maintainer", "args", "heading"),
	[
		("", "grouping.group_by_area = true", [], BY_AREA),
		("grouping.group_by_area = true", "", [], BY_AREA),
		("grouping.group_by_area = true", "grouping.group_by_type = true", [], BY_TYPE),
		("grouping.group_by_area = true", "grouping.group_by_type = false", [], BY_AREA),
		("grouping.group_by_area = true", "grouping.group_by_area = false", [], BY_TYPE),
		("", "grouping.group_by_type = false", [], FLAT),
		("", "grouping.group_by_type = false", ["--group-by-type"], BY_TYPE),
		("", "grouping.group_by_area = true", ["--group-by-type"], BY_TYPE),
		("", "grouping.group_by_area = true", ["--no-group-by-area"], BY_TYPE),
		("", "grouping.group_by_type = true", ["--group-by-area"], BY_AREA),
	],
)
def test_grouping_precedence(github, llm, config_file, operator, maintainer, args, heading):
	_write_config(config_file, operator)
	github.config_files["owner/repo"] = (AREAS + maintainer).encode()

	notes = _publish(github, config_file, *args)

	assert [h for h in (BY_TYPE, BY_AREA, FLAT) if h in notes] == [heading]


def test_ai_note(github, llm, config_file):
	link = "[Pretty Release Notes](https://github.com/barredterra/pretty_release_notes)"
	github.config_files["owner/repo"] = b'prompt = "Maintainer"'
	notes = _publish(github, config_file)
	assert "<summary>AI content</summary>" in notes
	assert link in notes
	assert "an LLM (OpenAI o3)" in notes

	_write_config(config_file, 'ai_note = "Operator"')
	notes = _publish(github, config_file)
	assert "Operator" in notes
	assert link not in notes

	github.config_files["owner/repo"] = b'ai_note = "Written by {model}. {other} {0}"'
	notes = _publish(github, config_file)
	assert "Written by OpenAI o3. {other} {0}" in notes
	assert "Operator" not in notes

	github.config_files["owner/repo"] = b'ai_note = ""'
	assert "AI content" not in _publish(github, config_file)


def test_ai_note_of_library(github, llm):
	builder = ReleaseNotesBuilder().with_github_token("gh-token").with_llm("llm-key").with_ai_note("From {model}")
	client = builder.with_database("sqlite", no_read=True, no_write=True).build()

	assert "From OpenAI o3" in client.generate_release_notes("owner", "repo", "v1.0.0")


def test_flag_wins_over_force_use_commits(github, llm, config_file):
	github.config_files["owner/repo"] = b"force_use_commits = true"

	with patch.object(github, "get_tag_commits", create=True, return_value=[]) as get_commits:
		_publish(github, config_file, "--no-force-use-commits")
		get_commits.assert_not_called()

		_publish(github, config_file)
		get_commits.assert_called_once()


def test_filters_that_are_missing_keep_the_value_of_the_operator(github, llm, config_file):
	_write_config(config_file, 'filters.exclude_change_types = ["fix"]\nfilters.exclude_authors = ["dev"]')

	github.config_files["owner/repo"] = b"filters.exclude_change_types = []"
	notes = _publish(github, config_file)
	assert "first" in notes
	assert "second" in notes
	assert "**Authors**" not in notes

	github.config_files["owner/repo"] = b"filters.exclude_authors = []"
	notes = _publish(github, config_file)
	assert "Summary of fix(stock): first" not in notes
	assert "Summary of chore: second" in notes
	assert "**Authors**: @dev" in notes


@pytest.mark.parametrize("repo", ["frappe/erpnext", "Frappe/ERPNext"])
@pytest.mark.parametrize("operator_repo", ["frappe/erpnext", "Frappe/ERPNext", "FRAPPE/ERPNEXT"])
def test_area_headings_replace_those_of_operator_and_defaults(github, llm, config_file, repo, operator_repo):
	# GitHub repository names are case-insensitive, and frappe/erpnext has default areas
	_write_config(config_file, f'grouping.repo_area_headings."{operator_repo}" = {{ stock = "Operator" }}')
	github.config_files[repo] = f"{AREAS}grouping.group_by_area = true".encode()

	result = _run("generate", config_file, repo, "v1.0.0", "--yes")

	assert result.exit_code == 0, result.output
	assert "## Warehouse" in github.published[0]


def test_other_headings(github, llm, config_file):
	github.config_files["owner/repo"] = b'grouping.type_headings = { fix = "Repairs" }'

	assert "## Repairs" in _publish(github, config_file)


ALL_SETTINGS = """
prompt = "Maintainer"

[filters]
exclude_change_types = []
exclude_change_labels = []
exclude_authors = ["dev"]

[grouping]
group_by_area = true
area_headings = { stock = "Warehouse" }
general_heading = "Everything Else"
"""


def test_poll_uses_the_file_only_for_its_repository(github, llm, config_file):
	github.config_files["owner/first"] = ALL_SETTINGS.encode()

	result = _run("poll", config_file)

	assert result.exit_code == 0, result.output
	first, second = github.published
	assert "## Warehouse" in first
	assert "Summary of chore: second" in first
	assert "**Authors**" not in first
	assert "## Bug Fixes" in second
	assert "Summary of chore: second" not in second
	assert "**Authors**: @dev" in second
	assert [prompt.startswith("Maintainer") for prompt in llm.prompts] == [True, True, False]


def test_library_client_uses_the_file_only_for_its_repository(github, llm, config_file):
	github.config_files["owner/first"] = ALL_SETTINGS.encode()
	config = TomlConfigLoader(config_file).load()
	original_config = deepcopy(config)
	client = ReleaseNotesClient(config)

	before = client.generate_release_notes("owner", "second", "v1.0.0")
	assert "## Warehouse" in client.generate_release_notes("owner", "first", "v1.0.0")

	assert client.generate_release_notes("owner", "second", "v1.0.0") == before
	assert config == original_config


INVALID_FILES = [
	('prompt_path = "/etc/passwd"', "'prompt_path' is not allowed"),
	('[llm]\nmodel = "openai:expensive"', "'llm' is not allowed"),
	('[github]\ntoken = "secret"', "'github' is not allowed"),
	('[database]\nname = "/tmp/other"', "'database' is not allowed"),
	('[grouping.repo_area_headings."owner/other"]\nstock = "Stock"', "'grouping.repo_area_headings' is not allowed"),
	("[filters]\nexclude_types = []", "'filters.exclude_types' is not allowed"),
	('"two\\nlines" = 1', r"'two\nlines' is not allowed"),
	('[filters]\nexclude_change_types = "chore"', "filters.exclude_change_types must be a list of strings"),
	("[filters]\nexclude_change_types = [1]", "filters.exclude_change_types must be a list of strings"),
	("filters = []", "filters must be a table"),
	('force_use_commits = "false"', "force_use_commits must be true or false"),
	("[grouping]\ngroup_by_area = 1", "grouping.group_by_area must be true or false"),
	('[grouping]\narea_headings = ["stock"]', "grouping.area_headings must be a table of strings"),
	("[grouping.type_headings]\nfix = 1", "grouping.type_headings must be a table of strings"),
	("[grouping]\nother_heading = 1", "grouping.other_heading must be a string"),
	("prompt = 1", "prompt must be a string"),
	("ai_note = false", "ai_note must be a string"),
	('prompt_preset = "../secret"', "prompt_preset must be one of: default, frappe"),
	('prompt = "text"\nprompt_preset = "frappe"', "either prompt or prompt_preset"),
	("[grouping", "Expected ']'"),
	("prompt = " + "[" * 19_000, ""),  # the TOML parser is recursive
	(b'prompt = "\xff"', "utf-8"),
	('prompt = "' + "a" * 20_000 + '"', "larger than 20000 bytes"),
]


@pytest.mark.parametrize(("content", "message"), INVALID_FILES)
@pytest.mark.parametrize("command", ["generate", "preview"])
def test_invalid_file_stops_the_command(github, llm, config_file, command, content, message):
	github.config_files["owner/repo"] = content if isinstance(content, bytes) else content.encode()

	target = {"generate": ["owner/repo", "v1.0.0", "--yes"], "preview": ["owner/repo", "1"]}[command]
	result = _run(command, config_file, *target)

	assert result.exit_code == 1
	assert isinstance(result.exception, SystemExit)
	assert result.stdout == ""
	assert len(result.stderr.splitlines()) == 1
	assert "Invalid .github/pretty-release-notes.toml in owner/repo: " in result.stderr
	assert message in result.stderr
	assert "secret" not in result.stderr
	assert llm.asked == []
	assert github.published == []


def test_library_raises_value_error_for_invalid_file(github, llm, config_file):
	github.config_files["owner/repo"] = b"prompt_path = 'config.toml'"
	client = ReleaseNotesClient(TomlConfigLoader(config_file).load())

	with pytest.raises(RepositoryConfigError, match="owner/repo") as exc_info:
		client.generate_release_notes("owner", "repo", "v1.0.0")

	assert isinstance(exc_info.value, ValueError)
	# Existing notes can be published without the file
	assert client.update_github_release("owner", "repo", "v1.0.0", "# Notes")


def test_poll_retries_release_with_invalid_file_and_continues(github, llm, config_file):
	github.config_files["owner/first"] = b"[llm]"

	result = _run("poll", config_file)

	assert result.exit_code == 0, result.output
	assert "FAILED owner/first v1.0.0: Invalid .github/pretty-release-notes.toml" in result.stderr
	assert len(github.published) == 1
	assert "Done owner/second v1.0.0" in result.stdout

	github.config_files.clear()
	result = _run("poll", config_file)

	assert "Done owner/first v1.0.0" in result.stdout
	assert len(github.published) == 2


def test_file_that_cannot_be_read_stops_the_command(github, llm, config_file):
	with patch.object(github, "get_file", side_effect=HTTPError("403 Client Error: Forbidden")):
		result = _run("generate", config_file, "owner/repo", "v1.0.0", "--yes")

	assert result.exit_code == 1
	assert len(result.stderr.splitlines()) == 1
	assert "403 Client Error" in result.stderr
	assert github.published == []


def test_progress_shows_that_the_file_is_used(github, llm, config_file):
	class CollectingReporter(ProgressReporter):
		def __init__(self):
			self.messages: list[str] = []

		def report(self, event: ProgressEvent) -> None:
			self.messages.append(event.message)

	reporter = CollectingReporter()
	client = ReleaseNotesClient(TomlConfigLoader(config_file).load(), reporter)
	message = "Using .github/pretty-release-notes.toml from owner/repo"

	client.generate_release_notes("owner", "repo", "v1.0.0")
	assert message not in reporter.messages

	github.config_files["owner/repo"] = b""
	client.generate_release_notes("owner", "repo", "v1.0.0")
	assert message in reporter.messages


def test_preview_prints_only_the_summary(github, llm, config_file):
	github.config_files["owner/repo"] = b'prompt = "Maintainer"'

	result = _run("preview", config_file, "owner/repo", "1")

	assert result.stdout == "Summary of fix(stock): first\n"
	assert result.stderr == ""
