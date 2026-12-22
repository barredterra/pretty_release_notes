"""Use the library inside an app: threads, custom caches and interrupted runs."""

import threading
import time
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import pytest

from pretty_release_notes import (
	DatabaseConfig,
	GitHubConfig,
	LLMConfig,
	ProgressEvent,
	ProgressReporter,
	ReleaseNotesBuilder,
	ReleaseNotesClient,
	ReleaseNotesConfig,
	Repository,
)
from pretty_release_notes.database import SQLiteDatabase, open_db

from .test_failed_summaries import FakeGitHub, FakeLLM


class CallbackReporter(ProgressReporter):
	def __init__(self, callback: Callable[[ProgressEvent], None]):
		self.callback = callback

	def report(self, event: ProgressEvent) -> None:
		self.callback(event)


class DictCache(dict[tuple[str, str, str], str]):
	"""The cache of an app. It is falsy when it is empty."""

	def get_sentence(self, repository: Repository, key: str) -> str | None:
		return self.get((repository.owner, repository.name, key))

	def store_sentence(self, repository: Repository, key: str, sentence: str) -> None:
		self[(repository.owner, repository.name, key)] = sentence


@pytest.fixture
def github():
	fake = FakeGitHub({n: f"fix: change {n}" for n in range(1, 31)})
	with patch("pretty_release_notes.generator.GitHubClient", return_value=fake):
		yield fake


@pytest.fixture
def llm():
	fake = FakeLLM()
	with patch("pretty_release_notes.generator.get_chat_response", fake):
		yield fake


def _config(tmp_path: Path, **database) -> ReleaseNotesConfig:
	return ReleaseNotesConfig(
		github=GitHubConfig(token="gh-token"),
		llm=LLMConfig(api_key="llm-key"),
		database=DatabaseConfig(name=str(tmp_path / "cache"), **database),
	)


def _generate(client: ReleaseNotesClient) -> str:
	return client.generate_release_notes("owner", "repo", "v1.0.0")


def test_cache_and_progress_run_in_calling_thread(github, llm, tmp_path, monkeypatch):
	threads: dict[str, set[int]] = {"read": set(), "write": set(), "report": set()}
	get_sentence, store_sentence = SQLiteDatabase.get_sentence, SQLiteDatabase.store_sentence

	def spy_get(*args):
		threads["read"].add(threading.get_ident())
		return get_sentence(*args)

	def spy_store(*args):
		threads["write"].add(threading.get_ident())
		store_sentence(*args)

	monkeypatch.setattr(SQLiteDatabase, "get_sentence", spy_get)
	monkeypatch.setattr(SQLiteDatabase, "store_sentence", spy_store)
	reporter = CallbackReporter(lambda event: threads["report"].add(threading.get_ident()))
	llm.answers["fix: change 7"] = RuntimeError("timeout")
	client = ReleaseNotesClient(_config(tmp_path), reporter)

	with pytest.raises(Exception, match="timeout"):
		_generate(client)
	llm.answers.clear()
	_generate(client)  # reports cached summaries

	calling_thread = {threading.get_ident()}
	assert threads == {"read": calling_thread, "write": calling_thread, "report": calling_thread}


@pytest.mark.parametrize("error", [KeyboardInterrupt, RuntimeError])
def test_interrupted_run_keeps_finished_summaries_and_cancels_the_rest(github, llm, tmp_path, error):
	def slow_llm(content: str, **kwargs) -> str:
		answer: str = llm(content, **kwargs)
		if not answer.endswith("change 1"):
			time.sleep(0.3)
		return answer

	def interrupt(event: ProgressEvent) -> None:
		if "Summary of" in event.message:
			raise error

	with patch("pretty_release_notes.generator.get_chat_response", slow_llm), pytest.raises(error):
		_generate(ReleaseNotesClient(_config(tmp_path), CallbackReporter(interrupt)))

	assert len(llm.asked) < 30

	llm.asked.clear()
	_generate(ReleaseNotesClient(_config(tmp_path)))
	assert "fix: change 1" not in llm.asked
	assert len(llm.asked) == 29


def test_github_error_is_raised_after_other_summaries_are_cached(github, llm, tmp_path):
	def get_pr_patch(repository, pr_no: str) -> str:
		if pr_no == "1":
			raise ConnectionError("GitHub is down")
		return "some patch"

	with patch.object(github, "get_pr_patch", get_pr_patch), pytest.raises(ConnectionError):
		_generate(ReleaseNotesClient(_config(tmp_path)))
	assert len(llm.asked) == 29

	llm.asked.clear()
	_generate(ReleaseNotesClient(_config(tmp_path)))
	assert llm.asked == ["fix: change 1"]


def test_summary_is_stored_and_reported_while_others_are_in_progress(github, llm, tmp_path):
	cache = DictCache()
	first_is_ready = threading.Event()

	def report(event: ProgressEvent) -> None:
		if "Summary of fix: change 1 " in event.message and ("owner", "repo", "1") in cache:
			first_is_ready.set()

	def llm_waiting_for_first(content: str, **kwargs) -> str:
		answer: str = llm(content, **kwargs)
		if not answer.endswith("change 1"):
			assert first_is_ready.wait(timeout=10)
		return answer

	with patch("pretty_release_notes.generator.get_chat_response", llm_waiting_for_first):
		_generate(ReleaseNotesClient(_config(tmp_path), CallbackReporter(report), cache))

	assert len(cache) == 30


@pytest.mark.parametrize("no_read", [True, False])
@pytest.mark.parametrize("no_write", [True, False])
def test_custom_cache_replaces_cache_file(github, llm, tmp_path, no_read, no_write):
	cache = DictCache({("owner", "repo", "1"): "Cached summary"})
	client = (
		ReleaseNotesBuilder()
		.with_github_token("gh-token")
		.with_llm("llm-key")
		.with_database(db_name=str(tmp_path / "cache"), no_read=no_read, no_write=no_write)
		.with_cache(cache)
		.build()
	)

	notes = _generate(client)

	assert ("* Cached summary (" in notes) is not no_read
	assert len(llm.asked) == (30 if no_read else 29)
	assert len(cache) == (1 if no_write else 30)
	assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("db_type", ["csv", "sqlite"])
def test_cache_file_is_opened_once(github, llm, tmp_path, db_type):
	client = ReleaseNotesClient(_config(tmp_path, type=db_type))

	with patch("pretty_release_notes.generator.open_db", side_effect=open_db) as spy:
		notes = _generate(client)
	assert spy.call_count == 1

	llm.asked.clear()
	assert _generate(client) == notes
	assert llm.asked == []
