"""Run the CLI and the library with a fake GitHub and a fake LLM that fails for some changes."""

import json
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from requests import HTTPError, Response
from typer.testing import CliRunner

from pretty_release_notes import IncompleteReleaseNotesError, ReleaseNotesClient
from pretty_release_notes.core.config_loader import TomlConfigLoader
from pretty_release_notes.main import app
from pretty_release_notes.models import PullRequest, Repository

runner = CliRunner()


class FakeGitHub:
	"""Fake GitHubClient with one release that contains the given PRs.

	`config_files` has the content of the config file for each repository ("owner/repo") that has one.
	"""

	def __init__(self, titles: dict[int, str], bodies: dict[int, str] | None = None):
		self.titles = titles
		self.bodies = bodies or {}
		self.published: list[str] = []
		self.rejects_update = False
		self.config_files: dict[str, bytes] = {}

	def list_releases(self, owner: str, repo: str) -> list[dict]:
		return [{"tag_name": "v1.0.0"}]

	def get_repository(self, owner: str, name: str) -> Repository:
		return Repository(
			owner=owner,
			name=name,
			url=f"https://api.github.com/repos/{owner}/{name}",
			html_url=f"https://github.com/{owner}/{name}",
		)

	def get_file(self, repository: Repository, path: str) -> bytes | None:
		assert path == ".github/pretty-release-notes.toml"
		return self.config_files.get(f"{repository.owner}/{repository.name}")

	def get_release(self, repository: Repository, tag: str) -> dict:
		return {"id": 1, "body": ""}

	def generate_release_notes(self, repository: Repository, tag: str, previous_tag_name: str | None) -> dict:
		lines = [f"* {title} by @dev in {self._pr_url(n)}" for n, title in self.titles.items()]
		return {
			"body": "\n".join(
				[
					"## What's Changed",
					*lines,
					"## New Contributors",
					f"* @dev made their first contribution in {self._pr_url(1)}",
				]
			)
		}

	def get_pr(self, repository: Repository, pr_no: str) -> PullRequest:
		number = int(pr_no)
		return PullRequest(
			github=self,  # type: ignore[arg-type]
			repository=repository,
			id=number,
			title=self.titles[number],
			body=self.bodies.get(number, ""),
			html_url=self._pr_url(number),
			author="dev",
			labels=set(),
		)

	def get_closed_issues(self, repository: Repository, pr_no: str) -> list:
		return []

	def get_pr_patch(self, repository: Repository, pr_no: str) -> str:
		return "some patch"

	def get_pr_reviewers(self, repository: Repository, pr_no: str) -> set[str]:
		return set()

	def update_release(self, repository: Repository, release_id: str, body: str) -> None:
		if self.rejects_update:
			response = Response()
			response.status_code = 403
			raise HTTPError(response=response)
		self.published.append(body)

	def _pr_url(self, number: int) -> str:
		return f"https://github.com/owner/repo/pull/{number}"


class FakeLLM:
	"""Answer with "Summary of <title>". `answers` overrides the answer for a title, an exception is raised."""

	def __init__(self):
		self.answers: dict[str, str | Exception] = {}
		self.asked: list[str] = []
		self.prompts: list[str] = []

	def __call__(self, content: str, **kwargs) -> str:
		title = content.split("PR Title: ")[1].splitlines()[0]
		self.asked.append(title)
		self.prompts.append(content)
		answer = self.answers.get(title, f"Summary of {title}")
		if isinstance(answer, Exception):
			raise answer
		return answer


@pytest.fixture
def github() -> Iterator[FakeGitHub]:
	fake = FakeGitHub({1: "fix: first", 2: "fix: second", 3: "chore: third"})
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
	path.write_text(
		f"""
[github]
token = "gh-token"
owner = "owner"

[llm]
api_key = "llm-key"

[database]
type = "sqlite"
name = "{tmp_path / "cache"}"

[filters]
exclude_change_types = ["chore"]

[poll]
repos = ["owner/repo"]
"""
	)
	with (
		patch("pretty_release_notes.poll.STATE_DIR", tmp_path),
		patch("pretty_release_notes.poll.STATE_FILE", tmp_path / "state.json"),
	):
		yield path


def _generate(config_file: Path) -> str:
	client = ReleaseNotesClient(TomlConfigLoader(config_file).load())
	return client.generate_release_notes("owner", "repo", "v1.0.0")


def _run(command: str, config_file: Path, *args: str, user_input: str | None = None):
	return runner.invoke(app, [command, "--config-path", str(config_file), *args], input=user_input)


def test_generate_returns_notes_if_all_summaries_succeed(github, llm, config_file):
	# The excluded PR and the "New Contributors" line have no summary, but this is not a failure
	notes = _generate(config_file)

	assert "Summary of fix: first" in notes
	assert "Summary of fix: second" in notes
	assert sorted(llm.asked) == ["fix: first", "fix: second"]


@pytest.mark.parametrize("answer", [RuntimeError("invalid API key"), "", " \n", "- "])
def test_generate_raises_with_partial_notes(github, llm, config_file, answer):
	llm.answers["fix: first"] = answer

	with pytest.raises(IncompleteReleaseNotesError) as exc_info:
		_generate(config_file)

	error = exc_info.value
	assert "* fix: first by @dev" in error.notes
	assert "Summary of fix: second" in error.notes
	assert len(error.failed) == 1
	assert "PR #1: fix: first" in error.failed[0]
	assert error.failed[0] in str(error)
	if isinstance(answer, Exception):
		assert "RuntimeError: invalid API key" in error.failed[0]


def test_failure_of_reverted_pr_is_ignored(github, llm, config_file):
	# The PR and its revert are not in the notes, so their summaries are not necessary
	github.titles[4] = 'Revert "fix: first"'
	github.bodies[4] = "Reverts owner/repo#1"
	llm.answers["fix: first"] = RuntimeError("timeout")
	llm.answers['Revert "fix: first"'] = RuntimeError("timeout")

	notes = _generate(config_file)

	assert "Summary of fix: second" in notes
	assert "first" not in notes.split("## New Contributors")[0]


def test_poll_retries_release_with_failed_summaries(github, llm, config_file, tmp_path):
	llm.answers["fix: first"] = RuntimeError("invalid API key")

	result = _run("poll", config_file)

	assert result.exit_code == 0, result.output
	assert "FAILED owner/repo v1.0.0" in result.output
	assert github.published == []
	assert not (tmp_path / "state.json").exists()

	llm.answers.clear()
	llm.asked.clear()
	result = _run("poll", config_file)

	assert result.exit_code == 0, result.output
	assert llm.asked == ["fix: first"]  # the second summary comes from the cache
	assert len(github.published) == 1
	assert "Summary of fix: first" in github.published[0]
	assert "Summary of fix: second" in github.published[0]
	assert json.loads((tmp_path / "state.json").read_text())["processed"] == {"owner/repo": ["v1.0.0"]}


def test_cli_with_yes_does_not_publish_incomplete_notes(github, llm, config_file):
	llm.answers["fix: first"] = RuntimeError("invalid API key")

	result = _run("generate", config_file, "--yes", "repo", "v1.0.0")

	assert result.exit_code == 1
	assert github.published == []
	assert "Summary of fix: second" in result.stdout
	final_error = result.stderr.split("Could not summarize 1 change")[1]
	assert "PR #1: fix: first: RuntimeError: invalid API key" in final_error


@pytest.mark.parametrize(("user_input", "publish_count"), [("\n", 0), ("n\n", 0), ("y\n", 1)])
def test_cli_asks_before_it_publishes_incomplete_notes(github, llm, config_file, user_input, publish_count):
	llm.answers["fix: first"] = RuntimeError("invalid API key")

	result = _run("generate", config_file, "repo", "v1.0.0", user_input=user_input)

	assert result.exit_code == 0, result.output
	assert "Publish anyway?" in result.output
	assert len(github.published) == publish_count


def test_cli_exits_with_error_if_github_rejects_update(github, llm, config_file):
	github.rejects_update = True

	result = _run("generate", config_file, "--yes", "repo", "v1.0.0")

	assert result.exit_code == 1
	assert "GitHub rejected the release notes update" in result.stderr


@pytest.mark.parametrize("rejects_update", [True, False])
def test_library_reports_if_github_accepted_update(github, config_file, rejects_update):
	github.rejects_update = rejects_update
	client = ReleaseNotesClient(TomlConfigLoader(config_file).load())

	updated = client.update_github_release("owner", "repo", "v1.0.0", "# Notes")

	assert updated is (not rejects_update)
