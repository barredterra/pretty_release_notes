"""High-level API for library usage of pretty_release_notes."""

from pathlib import Path

from .core.config import (
	DEFAULT_AI_NOTE,
	DatabaseConfig,
	FilterConfig,
	GitHubConfig,
	GroupingConfig,
	LLMConfig,
	PromptPreset,
	ReleaseNotesConfig,
)
from .core.interfaces import NullProgressReporter, ProgressReporter
from .database import SummaryCache
from .generator import ReleaseNotesGenerator
from .llm import DEFAULT_MODEL, ReasoningEffort


class ReleaseNotesClient:
	"""High-level client for generating release notes.

	Args:
		config: Configuration
		progress_reporter: Receives progress events
		cache: Stores the summaries. Default: the CSV or SQLite file from the configuration

	The progress reporter and the cache are always called in the thread that calls the client.
	"""

	def __init__(
		self,
		config: ReleaseNotesConfig,
		progress_reporter: ProgressReporter | None = None,
		cache: SummaryCache | None = None,
	):
		self.config = config
		self.progress_reporter = progress_reporter or NullProgressReporter()
		self.cache = cache

	def generate_release_notes(
		self,
		owner: str,
		repo: str,
		tag: str,
		previous_tag_name: str | None = None,
	) -> str:
		"""Generate release notes for a repository and tag.

		Args:
			owner: Repository owner
			repo: Repository name
			tag: Git tag for the release
			previous_tag_name: Optional previous tag to use as starting point

		Returns:
			Formatted release notes as markdown

		Raises:
			IncompleteReleaseNotesError: If the summary of any change failed
			RepositoryConfigError: If the config file in the repository is not valid
		"""
		generator = ReleaseNotesGenerator(self.config, self.progress_reporter, self.cache)
		generator.initialize_repository(owner, repo)
		return generator.generate(tag, previous_tag_name)

	def update_github_release(
		self,
		owner: str,
		repo: str,
		tag: str,
		notes: str,
	) -> bool:
		"""Update release notes on GitHub.

		Args:
			owner: Repository owner
			repo: Repository name
			tag: Git tag for the release
			notes: New release notes content

		Returns:
			False if GitHub rejected the update with 403, True otherwise
		"""
		generator = ReleaseNotesGenerator(self.config, self.progress_reporter)
		generator.initialize_repository(owner, repo)
		return generator.update_on_github(notes, tag)


class ReleaseNotesBuilder:
	"""Builder pattern for constructing ReleaseNotesClient."""

	def __init__(self):
		self._github_token = None
		self._llm_key = None
		self._llm_model = DEFAULT_MODEL
		self._max_patch_size = 10000
		self._reasoning_effort = None
		self._db_type = "sqlite"
		self._db_name = "stored_lines"
		self._db_read_enabled = True
		self._db_write_enabled = True
		self._cache: SummaryCache | None = None
		self._filters = FilterConfig()
		self._grouping = GroupingConfig()
		self._prompt: str | None = None
		self._prompt_path: Path | None = None
		self._prompt_preset: PromptPreset = "default"
		self._force_use_commits = False
		self._ai_note = DEFAULT_AI_NOTE
		self._progress_reporter = None

	def with_github_token(self, token: str) -> "ReleaseNotesBuilder":
		"""Set GitHub authentication token."""
		self._github_token = token
		return self

	def with_llm(
		self,
		api_key: str,
		model: str = DEFAULT_MODEL,
		max_patch_size: int = 10000,
		reasoning_effort: ReasoningEffort | None = None,
	) -> "ReleaseNotesBuilder":
		"""Set LLM configuration."""
		self._llm_key = api_key
		self._llm_model = model
		self._max_patch_size = max_patch_size
		self._reasoning_effort = reasoning_effort
		return self

	def with_openai(
		self,
		api_key: str,
		model: str = DEFAULT_MODEL,
		max_patch_size: int = 10000,
		reasoning_effort: ReasoningEffort | None = None,
	) -> "ReleaseNotesBuilder":
		"""Backward-compatible alias for with_llm()."""
		return self.with_llm(
			api_key=api_key,
			model=model,
			max_patch_size=max_patch_size,
			reasoning_effort=reasoning_effort,
		)

	def with_database(
		self,
		db_type: str = "sqlite",
		db_name: str = "stored_lines",
		no_read: bool = False,
		no_write: bool = False,
	) -> "ReleaseNotesBuilder":
		"""Configure database for caching generated summaries."""
		self._db_type = db_type
		self._db_name = db_name
		self._db_read_enabled = not no_read
		self._db_write_enabled = not no_write
		return self

	def with_cache(self, cache: SummaryCache) -> "ReleaseNotesBuilder":
		"""Store summaries in your own cache instead of a CSV or SQLite file.

		`no_read` and `no_write` of with_database() also apply to this cache.
		"""
		self._cache = cache
		return self

	def with_filters(
		self,
		exclude_types: set[str] | None = None,
		exclude_labels: set[str] | None = None,
		exclude_authors: set[str] | None = None,
	) -> "ReleaseNotesBuilder":
		"""Set filters for excluding specific types, labels, or authors.

		A filter that is not set keeps its default. An empty set disables the filter.
		"""
		if exclude_types is not None:
			self._filters.exclude_change_types = exclude_types
		if exclude_labels is not None:
			self._filters.exclude_change_labels = exclude_labels
		if exclude_authors is not None:
			self._filters.exclude_authors = exclude_authors
		return self

	def with_grouping(
		self,
		group_by_type: bool = True,
		type_headings: dict[str, str] | None = None,
		other_heading: str = "Other Changes",
		group_by_area: bool = False,
		repo_area_headings: dict[str, dict[str, str]] | None = None,
		general_heading: str = "General",
	) -> "ReleaseNotesBuilder":
		"""Configure output grouping by conventional commit type or by area.

		Args:
			group_by_type: Enable grouping by type
			type_headings: Custom mapping of types to section headings
			other_heading: Heading for uncategorized changes
			group_by_area: Enable grouping by area (takes precedence over group_by_type)
			repo_area_headings: Per repo ("owner/repo"), a mapping of scopes and labels to area headings
			general_heading: Heading for changes that match no area or several areas
		"""
		self._grouping = GroupingConfig(
			group_by_type=group_by_type,
			other_heading=other_heading,
			group_by_area=group_by_area,
			general_heading=general_heading,
		)
		if type_headings:
			self._grouping.type_headings = type_headings
		if repo_area_headings:
			self._grouping.repo_area_headings = repo_area_headings
		return self

	def with_prompt(self, text: str) -> "ReleaseNotesBuilder":
		"""Set a custom prompt as text. Wins over a prompt file and a preset."""
		self._prompt = text
		return self

	def with_prompt_file(self, path: Path) -> "ReleaseNotesBuilder":
		"""Set custom prompt file path. Wins over a preset."""
		self._prompt_path = path
		return self

	def with_prompt_preset(self, name: PromptPreset) -> "ReleaseNotesBuilder":
		"""Use one of the built-in prompts: "default" or "frappe"."""
		self._prompt_preset = name
		return self

	def with_force_commits(self, force: bool = True) -> "ReleaseNotesBuilder":
		"""Force using commits even when PRs are available."""
		self._force_use_commits = force
		return self

	def with_ai_note(self, text: str) -> "ReleaseNotesBuilder":
		"""Set the text of the "AI content" section. "{model}" is the name of the model. "" removes the section."""
		self._ai_note = text
		return self

	def with_progress_reporter(self, reporter: ProgressReporter) -> "ReleaseNotesBuilder":
		"""Set custom progress reporter."""
		self._progress_reporter = reporter
		return self

	def build(self) -> ReleaseNotesClient:
		"""Build the client with configured options.

		Raises:
			ValueError: If required configuration is missing
		"""
		if not self._github_token:
			raise ValueError("GitHub token is required")
		if not self._llm_key:
			raise ValueError("LLM API key is required")

		config = ReleaseNotesConfig(
			github=GitHubConfig(token=self._github_token),
			llm=LLMConfig(
				api_key=self._llm_key,
				model=self._llm_model,
				max_patch_size=self._max_patch_size,
				reasoning_effort=self._reasoning_effort,
			),
			database=DatabaseConfig(
				type=self._db_type,
				name=self._db_name,
				read_enabled=self._db_read_enabled,
				write_enabled=self._db_write_enabled,
			),
			filters=self._filters,
			grouping=self._grouping,
			prompt=self._prompt,
			prompt_path=self._prompt_path,
			prompt_preset=self._prompt_preset,
			force_use_commits=self._force_use_commits,
			ai_note=self._ai_note,
		)

		return ReleaseNotesClient(config, self._progress_reporter, self._cache)
