"""Run the CLI like a script or a CI job does, with a fake GitHub and a fake LLM."""

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from requests import ConnectionError, HTTPError
from typer.testing import CliRunner

from pretty_release_notes.core.config import FilterConfig
from pretty_release_notes.core.config_loader import DictConfigLoader, EnvConfigLoader, TomlConfigLoader
from pretty_release_notes.generator import ReleaseNotesGenerator
from pretty_release_notes.main import app
from tests.test_failed_summaries import FakeGitHub, FakeLLM

runner = CliRunner()

CONFIG = """
[github]
token = "file-token"
owner = "owner"

[llm]
api_key = "file-key"
"""


@pytest.fixture(autouse=True)
def default_config_path(tmp_path: Path) -> Iterator[Path]:
	"""There is no config file until a test writes one."""
	path = tmp_path / "home" / "config.toml"
	path.parent.mkdir()
	with patch.object(TomlConfigLoader, "DEFAULT_CONFIG_PATH", path):
		yield path


@pytest.fixture
def credentials(monkeypatch) -> None:
	monkeypatch.setenv("GH_TOKEN", "env-token")
	monkeypatch.setenv("LLM_API_KEY", "env-key\n")


@pytest.fixture
def github() -> Iterator[FakeGitHub]:
	fake = FakeGitHub({1: "fix: first", 2: "feat: second", 3: "chore: third"})
	with (
		patch("pretty_release_notes.main.GitHubClient", return_value=fake),
		patch("pretty_release_notes.generator.GitHubClient", return_value=fake),
	):
		yield fake


@pytest.fixture
def llm() -> Iterator[FakeLLM]:
	fake = FakeLLM()
	with patch("pretty_release_notes.generator.get_chat_response", fake):
		yield fake


def _generate(*args: str):
	return runner.invoke(app, ["generate", "--no-database", *args])


def _assert_error(result, *expected: str) -> None:
	"""The command printed one line to stderr and failed without a traceback."""
	assert result.exit_code == 1, result.output
	assert isinstance(result.exception, SystemExit)
	assert len(result.stderr.splitlines()) == 1
	for text in expected:
		assert text in result.stderr


def test_generate_without_config_file(credentials, github, llm):
	result = _generate("owner/repo", "v1.0.0", "--yes")

	assert result.exit_code == 0, result.output
	assert len(github.published) == 1
	assert "Summary of fix: first" in github.published[0]
	# The default filters apply
	assert sorted(llm.asked) == ["feat: second", "fix: first"]


def test_environment_wins_over_config_file(credentials, default_config_path):
	default_config_path.write_text(CONFIG)

	config = TomlConfigLoader().load()

	assert config.github.token == "env-token"
	assert config.github.owner == "owner"
	assert config.llm.api_key == "env-key"


def test_empty_environment_variable_does_not_win(monkeypatch, default_config_path):
	monkeypatch.setenv("GH_TOKEN", "")
	default_config_path.write_text(CONFIG)

	assert TomlConfigLoader().load().github.token == "file-token"


def test_missing_config_file(monkeypatch):
	monkeypatch.setenv("GH_TOKEN", "env-token")

	_assert_error(_generate("owner/repo", "v1.0.0"), "pretty-release-notes setup", "GH_TOKEN", "LLM_API_KEY")


def test_missing_config_path_is_an_error_even_with_credentials(credentials, tmp_path):
	result = _generate("owner/repo", "v1.0.0", "--config-path", str(tmp_path / "missing.toml"))

	_assert_error(result, "missing.toml")


@pytest.mark.parametrize(
	("content", "message"),
	[
		("[github", "Invalid TOML in"),
		('[github]\ntoken = "file-token"', "llm.api_key is required"),
		(CONFIG.replace("file-token", "secret\\n"), "GitHub token must not contain line breaks"),
		(CONFIG.replace("file-key", "secret\\n"), "LLM API key must not contain line breaks"),
	],
)
def test_invalid_config(default_config_path, content, message):
	default_config_path.write_text(content)

	result = _generate("owner/repo", "v1.0.0")

	_assert_error(result, message)
	assert "secret" not in result.output


@pytest.mark.parametrize(
	("args", "message"),
	[
		(["repo", "v1.0.0"], "Invalid repository 'repo'"),
		(["owner/", "v1.0.0"], "Invalid repository 'owner/'"),
		(["https://github.com/owner/repo", "v1.0.0"], "Invalid repository"),
		(["owner/repo", "v1.0.0", "--owner", "other"], "not both"),
		(["owner/repo", "v1.0.0", "--prompt-path", "missing.txt"], "missing.txt"),
		(["owner/repo", "v1.0.0", "--model", "unknown:model"], "'unknown' is not a supported provider"),
	],
)
def test_invalid_arguments(credentials, github, args, message):
	_assert_error(_generate(*args), message)


@pytest.mark.parametrize("error", [HTTPError("404 Client Error: Not Found"), ConnectionError("no route")])
@pytest.mark.parametrize("command", ["generate", "label"])
def test_github_errors(credentials, github, llm, command, error):
	options = {"generate": ["--no-database"], "label": ["--label", "released"]}[command]

	with patch.object(github, "get_release", side_effect=error):
		result = runner.invoke(app, [command, "owner/repo", "v9.9.9", *options])

	_assert_error(result, "owner/repo v9.9.9", str(error))


def test_unexpected_error_keeps_traceback(credentials, github, llm):
	with patch.object(github, "get_release", side_effect=ValueError("bug")):
		result = _generate("owner/repo", "v1.0.0")

	assert isinstance(result.exception, ValueError)


@pytest.mark.parametrize("args", [["owner/repo"], ["repo", "--owner", "owner"]])
def test_label_accepts_owner_and_repo(credentials, args):
	with (
		patch("pretty_release_notes.main.GitHubClient") as client,
		patch("pretty_release_notes.main.label_release"),
	):
		result = runner.invoke(app, ["label", *args, "v1.0.0", "--label", "released"])

	assert result.exit_code == 0, result.output
	client.return_value.get_repository.assert_called_once_with("owner", "repo")


def test_poll_and_label_name_the_missing_setting(credentials):
	_assert_error(runner.invoke(app, ["poll"]), "[poll] repos")
	_assert_error(runner.invoke(app, ["label", "owner/repo", "v1.0.0"]), "--label")


@pytest.mark.parametrize(("args", "publish_count"), [([], 0), (["--yes"], 1)])
def test_output_does_not_ask(credentials, github, llm, tmp_path, args, publish_count):
	output = tmp_path / "notes.md"

	result = _generate("owner/repo", "v1.0.0", "--output", str(output), *args)

	assert result.exit_code == 0, result.output
	assert "Update release notes?" not in result.output
	assert "Summary of fix: first" in output.read_text()
	assert github.published == [output.read_text()] * publish_count


@pytest.mark.parametrize("args", [[], ["--yes"]])
def test_output_of_incomplete_notes_fails(credentials, github, llm, tmp_path, args):
	output = tmp_path / "notes.md"
	llm.answers["fix: first"] = RuntimeError("timeout")

	result = _generate("owner/repo", "v1.0.0", "--output", str(output), *args)

	assert result.exit_code == 1
	assert "Could not summarize 1 change" in result.stderr
	assert "Summary of feat: second" in output.read_text()
	assert github.published == []


def test_output_that_cannot_be_written(credentials, github, llm, tmp_path):
	result = _generate("owner/repo", "v1.0.0", "--yes", "--output", str(tmp_path / "missing" / "notes.md"))

	_assert_error(result, "notes.md")
	assert github.published == []


@pytest.mark.parametrize(
	("toml", "args", "expected"),
	[
		("", [], (False, True, False)),
		("force_use_commits = true", [], (True, True, False)),
		("force_use_commits = true", ["--no-force-use-commits"], (False, True, False)),
		("", ["--force-use-commits"], (True, True, False)),
		("grouping.group_by_type = false", [], (False, False, False)),
		("grouping.group_by_type = false", ["--group-by-type"], (False, True, False)),
		("", ["--no-group-by-type"], (False, False, False)),
		("grouping.group_by_area = true", [], (False, True, True)),
		("grouping.group_by_area = true", ["--no-group-by-area"], (False, True, False)),
		("grouping.group_by_area = true", ["--group-by-type"], (False, True, False)),
		("", ["--group-by-type", "--group-by-area"], (False, True, True)),
	],
)
def test_flags_win_over_config_file_only_if_given(default_config_path, github, llm, toml, args, expected):
	default_config_path.write_text(toml + CONFIG)

	generators = []

	def create_generator(*args, **kwargs) -> ReleaseNotesGenerator:
		generators.append(ReleaseNotesGenerator(*args, **kwargs))
		return generators[-1]

	with patch("pretty_release_notes.main.ReleaseNotesGenerator", create_generator):
		_generate("repo", "v1.0.0", "--model", "anthropic:some-model", *args)

	[generator] = generators
	flags = (generator.force_use_commits, generator.grouping.group_by_type, generator.grouping.group_by_area)
	assert flags == expected
	assert generator.llm_model == "anthropic:some-model"


def test_prompt_options_win_over_config_file(default_config_path, github, llm, tmp_path):
	configured_path = tmp_path / "configured.txt"
	configured_path.write_text("Configured prompt")
	other_path = tmp_path / "other.txt"
	other_path.write_text("Other prompt")
	default_config_path.write_text(f'prompt_path = "{configured_path}"\n{CONFIG}')

	def get_prompt(*args: str) -> str:
		result = _generate("repo", "v1.0.0", "--yes", *args)
		assert result.exit_code == 0, result.output
		prompt: str = llm.prompts[-1]
		return prompt

	assert get_prompt().startswith("Configured prompt")
	assert "DocType" in get_prompt("--prompt-preset", "frappe")
	assert get_prompt("--prompt-preset", "frappe", "--prompt-path", str(other_path)).startswith("Other prompt")


def test_preview_prints_only_the_summary(credentials, github, llm):
	llm.answers["chore: third"] = " - Updates the *docs*.\n"

	# The default filters exclude this PR
	result = runner.invoke(app, ["preview", "owner/repo", "3"])

	assert result.exit_code == 0, result.output
	assert result.stdout == "Updates the *docs*.\n"
	assert result.stderr == ""


def test_preview_does_not_use_cache_or_publish(default_config_path, github, llm, tmp_path):
	cache = tmp_path / "cache.sqlite"
	default_config_path.write_text(f'{CONFIG}[database]\ntype = "sqlite"\nname = "{cache}"')

	runner.invoke(app, ["preview", "repo", "1"])
	assert not cache.exists()

	runner.invoke(app, ["generate", "repo", "v1.0.0", "--output", str(tmp_path / "notes.md")])
	assert cache.exists()
	cached = cache.read_bytes()

	llm.answers["fix: first"] = "New summary"
	result = runner.invoke(app, ["preview", "repo", "1"])

	assert result.stdout == "New summary\n"
	assert cache.read_bytes() == cached
	assert github.published == []


def test_preview_options_win_over_config_file(default_config_path, github, llm, tmp_path):
	prompt_file = tmp_path / "prompt.txt"
	prompt_file.write_text("My prompt")
	default_config_path.write_text(f'prompt_path = "{prompt_file}"\n{CONFIG}model = "openai:file-model"')
	default_config_path.rename(tmp_path / "other.toml")
	args = ["preview", "repo", "1", "--owner", "other", "--config-path", str(tmp_path / "other.toml")]
	overrides = ["--prompt-preset", "frappe", "--model", "anthropic:some-model", "--reasoning-effort", "high"]

	with (
		patch("pretty_release_notes.generator.get_chat_response", wraps=llm) as ask,
		patch.object(github, "get_repository", wraps=github.get_repository) as get_repository,
	):
		runner.invoke(app, args)
		runner.invoke(app, [*args, *overrides])
		runner.invoke(app, [*args, *overrides, "--prompt-path", str(prompt_file)])

	from_file, preset, path = (call.kwargs for call in ask.call_args_list)
	assert from_file["content"].startswith("My prompt")
	assert (from_file["model"], from_file["reasoning_effort"]) == ("openai:file-model", None)
	assert "DocType" in preset["content"]
	assert (preset["model"], preset["reasoning_effort"]) == ("anthropic:some-model", "high")
	assert path["content"].startswith("My prompt")
	get_repository.assert_called_with("other", "repo")


def test_preview_errors(credentials, github, llm):
	llm.answers["fix: first"] = RuntimeError("invalid API key\nSee the docs")
	result = runner.invoke(app, ["preview", "owner/repo", "1"])
	_assert_error(result, "PR #1: fix: first", "invalid API key See the docs")
	assert result.stdout == ""

	with patch.object(github, "get_pr", side_effect=HTTPError("404 Client Error: Not Found")):
		_assert_error(runner.invoke(app, ["preview", "owner/repo", "9"]), "owner/repo#9", "404")

	_assert_error(runner.invoke(app, ["preview", "repo", "1"]), "Invalid repository 'repo'")
	_assert_error(runner.invoke(app, ["preview", "owner/repo", "1", "--prompt-path", "missing.txt"]), "missing.txt")
	_assert_error(runner.invoke(app, ["preview", "owner/repo", "1", "--model", "unknown:model"]), "'unknown'")
	_assert_error(runner.invoke(app, ["preview", "owner/repo", "1", "--reasoning-effort", "huge"]), "huge")


def _load_filters(source: str, tmp_path: Path, disable_types: bool) -> FilterConfig:
	if source == "dict":
		values = {"github_token": "token", "llm_api_key": "key"}
		return DictConfigLoader(values | ({"exclude_types": []} if disable_types else {})).load().filters

	path = tmp_path / source
	if source == "env":
		path.write_text("GH_TOKEN=token\nLLM_API_KEY=key\n" + ("EXCLUDE_PR_TYPES=\n" if disable_types else ""))
		return EnvConfigLoader(str(path)).load().filters

	path.write_text(CONFIG + ("[filters]\nexclude_change_types = []" if disable_types else ""))
	return TomlConfigLoader(path).load().filters


@pytest.mark.filterwarnings("ignore:.*ConfigLoader is deprecated:DeprecationWarning")
@pytest.mark.parametrize("source", ["toml", "dict", "env"])
def test_filters_have_defaults_and_can_be_disabled(tmp_path, source):
	assert _load_filters(source, tmp_path, disable_types=False) == FilterConfig()
	assert _load_filters(source, tmp_path, disable_types=True) == FilterConfig(exclude_change_types=set())
