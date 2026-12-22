import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import Any, cast

from requests import HTTPError

from .core.config import ReleaseNotesConfig
from .core.interfaces import NullProgressReporter, ProgressEvent, ProgressReporter
from .core.repository_config import REPOSITORY_CONFIG_PATH, override_format, parse_repository_config
from .database import SummaryCache, open_db
from .github_client import GitHubClient
from .llm import format_model_name, get_chat_response
from .models import ReleaseNotes, ReleaseNotesLine, Repository
from .models.change import Change


def _unwrap_retry_error(error: Exception) -> Exception:
	while True:
		last_attempt = getattr(error, "last_attempt", None)
		exception_getter = cast(Callable[[], object] | None, getattr(last_attempt, "exception", None))
		if exception_getter is None:
			return error
		last_exception: object = exception_getter()
		if not isinstance(last_exception, Exception) or last_exception is error:
			return error
		error = last_exception


def _format_error(error: Exception) -> str:
	unwrapped_error = _unwrap_retry_error(error)
	error_message = str(unwrapped_error).strip()
	if not error_message:
		return unwrapped_error.__class__.__name__
	return f"{unwrapped_error.__class__.__name__}: {error_message}"


def _normalize_whitespace(value: str) -> str:
	return " ".join(value.split())


def _describe_change(change: object) -> str:
	title = getattr(change, "title", None)
	if isinstance(title, str) and title.strip():
		pr_id = getattr(change, "id", None)
		prefix = f"PR #{pr_id}" if pr_id is not None else "PR"
		return f"{prefix}: {_normalize_whitespace(title)}"

	message = getattr(change, "message", None)
	if isinstance(message, str) and message.strip():
		commit_id = getattr(change, "id", None)
		short_commit_id = str(commit_id)[:7] if commit_id else None
		prefix = f"Commit {short_commit_id}" if short_commit_id else "Commit"
		first_line = _normalize_whitespace(message.splitlines()[0])
		return f"{prefix}: {first_line}"

	html_url = getattr(change, "html_url", None)
	if isinstance(html_url, str) and html_url.strip():
		return html_url

	return type(change).__name__


@contextmanager
def _thread_pool() -> Iterator[ThreadPoolExecutor]:
	"""Thread pool for network requests. If the `with` block fails, tasks that did not start are cancelled."""
	pool = ThreadPoolExecutor(max_workers=10)
	try:
		yield pool
	finally:
		pool.shutdown(cancel_futures=True)


class IncompleteReleaseNotesError(Exception):
	"""Some changes have no summary, because the LLM failed or returned an empty response.

	Attributes:
		notes: The partial release notes. A failed PR keeps its original line, a failed commit is missing.
		failed: One description for each failed change.
	"""

	def __init__(self, notes: str, failed: list[str]):
		super().__init__(notes, failed)
		self.notes = notes
		self.failed = failed

	def __str__(self) -> str:
		count = f"{len(self.failed)} change{'s' if len(self.failed) > 1 else ''}"
		return "\n- ".join([f"Could not summarize {count}:", *self.failed])


class ReleaseNotesGenerator:
	"""Generate release notes for one repository.

	Maintainers can define the format in a file in their repository. Its settings win over `config`.
	`format_overrides`, for example from the command line, win over both. See `override_format()`.

	Only GitHub and LLM requests run in worker threads. The cache and the progress reporter are always called
	in the calling thread, because they may depend on thread-local state, such as a database connection.
	"""

	def __init__(
		self,
		config: ReleaseNotesConfig,
		progress_reporter: ProgressReporter | None = None,
		cache: SummaryCache | None = None,
		format_overrides: dict[str, Any] | None = None,
	):
		self.config = config
		self.format_overrides = format_overrides or {}
		self.github = GitHubClient(config.github.token)
		self.repository: Repository | None = None
		self.progress = progress_reporter or NullProgressReporter()
		self.cache = cache

		# Store config values for easy access
		self.llm_api_key = config.llm.api_key
		self.llm_model = config.llm.model
		self.max_patch_size = config.llm.max_patch_size
		self.reasoning_effort = config.llm.reasoning_effort
		self.db_type = config.database.type
		self.db_name = config.database.name
		self.db_read_enabled = config.database.read_enabled
		self.db_write_enabled = config.database.write_enabled
		# This also reads the prompt, so that an unreadable file fails before any request
		self._set_format(config)

	def _set_format(self, config: ReleaseNotesConfig) -> None:
		config = override_format(config, self.format_overrides)
		self.exclude_change_types = config.filters.exclude_change_types
		self.exclude_change_labels = config.filters.exclude_change_labels
		self.exclude_authors = config.filters.exclude_authors
		self.grouping = config.grouping
		self.prompt_template = config.get_prompt()
		self.ai_note = config.ai_note
		self.force_use_commits = config.force_use_commits

	def _load_repository_config(self) -> None:
		"""Use the format from the file in the repository, if there is one."""
		assert self.repository is not None, "Repository must be initialized"
		content = self.github.get_file(self.repository, REPOSITORY_CONFIG_PATH)
		if content is None:
			self._set_format(self.config)
			return

		repo = f"{self.repository.owner}/{self.repository.name}"
		self._set_format(override_format(self.config, parse_repository_config(content, repo)))
		self.progress.report(ProgressEvent(type="info", message=f"Using {REPOSITORY_CONFIG_PATH} from {repo}"))

	def initialize_repository(self, owner: str, name: str):
		self.repository = self.github.get_repository(owner, name)

	def generate(self, tag: str, previous_tag_name: str | None = None) -> str:
		"""Generate release notes for a given tag.

		Args:
			tag: Git tag for the release
			previous_tag_name: Optional previous tag to use as starting point

		Raises:
			IncompleteReleaseNotesError: If the summary of any change failed. The other summaries are cached.
			RepositoryConfigError: If the config file in the repository is not valid.
		"""
		assert self.repository is not None, "Repository must be initialized before generating release notes"
		self._load_repository_config()
		release = self._get_release(tag)
		# GitHub returns null for a release that was created with empty notes
		old_body = release["body"] or ""

		self.progress.report(
			ProgressEvent(
				type="release_notes",
				message=old_body,
				metadata={"heading": "Current Release Notes"},
			)
		)

		if not previous_tag_name:
			previous_tag_name = get_previous_tag_name(old_body, self.repository)

		try:
			gh_notes = self.github.generate_release_notes(self.repository, tag, previous_tag_name)
			new_body = gh_notes["body"]
			self.progress.report(
				ProgressEvent(
					type="release_notes",
					message=new_body,
					metadata={"heading": "Regenerated by GitHub"},
				)
			)
		except HTTPError as e:
			if e.response.status_code not in [403, 404]:
				raise e

			self.progress.report(
				ProgressEvent(
					type="error",
					message="No permission to regenerate release notes, trying to proceed with old ones.",
				)
			)
			new_body = old_body

		self.progress.report(ProgressEvent(type="markdown", message="# Rewriting ..."))

		release_notes = ReleaseNotes.from_string(new_body)
		pr_start_time = time.time()
		self._get_prs_for_lines(release_notes.lines)
		pr_end_time = time.time()
		self.progress.report(
			ProgressEvent(
				type="success",
				message=f"Downloaded PRs in {pr_end_time - pr_start_time:.2f} seconds.",
			)
		)

		if self.force_use_commits or (
			not any(line.change for line in release_notes.lines) and "Full Changelog" in new_body
		):
			release_notes.lines = self._get_commit_lines(tag, previous_tag_name) + release_notes.lines

		process_start_time = time.time()
		with self._open_cache() as cache:
			self._process_lines(release_notes.lines, cache)
		process_end_time = time.time()
		self.progress.report(
			ProgressEvent(
				type="success",
				message=f"Processed lines in {process_end_time - process_start_time:.2f} seconds.",
			)
		)

		reviewers_start_time = time.time()
		release_notes.load_reviewers()
		reviewers_end_time = time.time()
		self.progress.report(
			ProgressEvent(
				type="success",
				message=f"Loaded reviewers in {reviewers_end_time - reviewers_start_time:.2f} seconds.",
			)
		)

		notes = release_notes.serialize(
			self.exclude_change_types,
			self.exclude_change_labels,
			self.exclude_authors,
			grouping=self.grouping,
			# Not str.format(): the note can come from an untrusted file and can contain other braces
			ai_note=self.ai_note.replace("{model}", format_model_name(self.llm_model)),
			repo=f"{self.repository.owner}/{self.repository.name}",
		)
		failed = release_notes.get_errors()
		if failed:
			raise IncompleteReleaseNotesError(notes, failed)

		return notes

	def summarize_pr(self, pr_no: int) -> ReleaseNotesLine:
		"""Return a line with the summary of one PR, or with the error. The cache and the filters are not used."""
		assert self.repository is not None, "Repository must be initialized before summarizing a PR"
		self._load_repository_config()
		line = ReleaseNotesLine(original_line="", change=self.github.get_pr(self.repository, str(pr_no)))
		self._summarize_line(line)
		return line

	def _get_prs_for_lines(self, lines: list["ReleaseNotesLine"]) -> None:
		"""Download info for all PRs in parallel."""
		with _thread_pool() as pool:
			# list() waits for all downloads and raises the first error
			list(pool.map(self._get_pr_for_line, lines))

	def _get_pr_for_line(self, line: "ReleaseNotesLine"):
		"""Download info for a single PR."""
		assert self.repository is not None, "Repository must be initialized"
		if line.pr_no and not line.is_new_contributor:
			line.change = self.github.get_pr(self.repository, line.pr_no)

	def _open_cache(self) -> AbstractContextManager[SummaryCache | None]:
		if self.cache is None and (self.db_read_enabled or self.db_write_enabled):
			return open_db(self.db_type, self.db_name)

		return nullcontext(self.cache)

	def _process_lines(self, lines: list["ReleaseNotesLine"], cache: SummaryCache | None) -> None:
		"""Set the summary or the error of each line that needs one."""
		assert self.repository is not None, "Repository must be initialized"

		lines_to_summarize = []
		for line in lines:
			if line.change and not line.is_new_contributor:
				if self._is_excluded(line.change):
					continue

				if cache is not None and self.db_read_enabled:
					line.sentence = cache.get_sentence(self.repository, line.change.get_summary_key())

				if not line.sentence:
					lines_to_summarize.append(line)
					continue

			self.progress.report(ProgressEvent(type="markdown", message=str(line)))

		with _thread_pool() as pool:
			futures = {pool.submit(self._summarize_line, line): line for line in lines_to_summarize}
			for future in as_completed(futures):
				if future.exception():
					# A GitHub request failed. Finish the other summaries first, the error is raised below.
					continue

				line = futures[future]
				if line.error:
					self.progress.report(ProgressEvent(type="error", message=line.error))
					continue

				assert line.change and line.sentence
				if cache is not None and self.db_write_enabled:
					cache.store_sentence(self.repository, line.change.get_summary_key(), line.sentence)
				self.progress.report(ProgressEvent(type="markdown", message=str(line)))

			for future in futures:
				future.result()

	def _is_excluded(self, change: Change) -> bool:
		if change.conventional_type in self.exclude_change_types:
			return True

		return bool(change.labels and change.labels & self.exclude_change_labels)

	def _summarize_line(self, line: "ReleaseNotesLine") -> None:
		"""Ask the LLM for a summary. This runs in a worker thread: do not use the cache or report progress here."""
		assert line.change is not None
		prompt = line.change.get_prompt(
			prompt_template=self.prompt_template,
			max_patch_size=self.max_patch_size,
		)

		try:
			summary = get_chat_response(
				content=prompt,
				model=self.llm_model,
				api_key=self.llm_api_key,
				reasoning_effort=self.reasoning_effort,
			)
			summary = summary.strip().lstrip(" -")
			if not summary:
				raise ValueError("LLM API returned an empty response")
			line.sentence = summary
		except Exception as e:
			line.error = (
				f"LLM API error ({format_model_name(self.llm_model)}) "
				f"for {_describe_change(line.change)}: {_format_error(e)}"
			)

	def update_on_github(self, new_body: str, tag: str) -> bool:
		"""Update release notes on GitHub. Return False if GitHub rejected the update with 403.

		GitHub also uses 403 for secondary rate limits, so the caller may retry later.
		"""
		assert self.repository is not None, "Repository must be initialized before updating release notes"
		release = self._get_release(tag)
		try:
			self.github.update_release(self.repository, release["id"], new_body)
			self.progress.report(ProgressEvent(type="success", message="Release notes updated successfully."))
			return True
		except HTTPError as e:
			if e.response.status_code != 403:
				raise e

			self.progress.report(
				ProgressEvent(
					type="error",
					message=f"GitHub rejected the release notes update (403), skipping: {e.response.text}",
				)
			)
			return False

	def _get_commit_lines(self, tag: str, previous_tag_name: str | None = None):
		assert self.repository is not None, "Repository must be initialized"
		if previous_tag_name:
			commits = self.github.get_diff_commits(self.repository, tag, previous_tag_name)
		else:
			commits = self.github.get_tag_commits(self.repository, tag)

		return (
			[
				# Add the same heading line for the commits, that is automatically added by GitHub for PRs
				ReleaseNotesLine(
					original_line="## What's Changed",
				)
			]
			+ [
				ReleaseNotesLine(
					original_line="",
					change=commit,
				)
				for commit in commits
			]
			+ [
				# Add an empty line to separate commits from full changelog
				ReleaseNotesLine(
					original_line="",
				)
			]
		)

	def _get_release(self, tag: str):
		assert self.repository is not None, "Repository must be initialized"
		return self.github.get_release(self.repository, tag)


def get_previous_tag_name(release_notes_body: str, repository: Repository) -> str | None:
	compare_url = f"https://github.com/{repository.owner}/{repository.name}/compare/"
	pos = release_notes_body.find(compare_url)
	if pos != -1:
		return release_notes_body[pos + len(compare_url) :].split("...")[0]

	return None
