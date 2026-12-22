from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, get_args

from ..llm import DEFAULT_MODEL, ReasoningEffort, normalize_reasoning_effort

# Each preset is a file in the prompts directory
PromptPreset = Literal["default", "frappe"]


@dataclass
class GitHubConfig:
	token: str
	owner: str | None = None

	def __post_init__(self):
		if not self.token:
			raise ValueError("GitHub token is required")
		# HTTP libraries reject such a header and print its value in the error message
		if "\n" in self.token or "\r" in self.token:
			raise ValueError("GitHub token must not contain line breaks")


@dataclass
class LLMConfig:
	api_key: str
	model: str = DEFAULT_MODEL
	max_patch_size: int = 10000
	reasoning_effort: ReasoningEffort | None = None

	def __post_init__(self):
		if not self.api_key:
			raise ValueError("LLM API key is required")
		if "\n" in self.api_key or "\r" in self.api_key:
			raise ValueError("LLM API key must not contain line breaks")
		self.reasoning_effort = normalize_reasoning_effort(self.reasoning_effort)


OpenAIConfig = LLMConfig


@dataclass
class DatabaseConfig:
	"""Database configuration for caching release note summaries.

	Attributes:
		type: Database backend type ("csv" or "sqlite")
		name: Database filename (without extension). If relative, stores in ~/.pretty-release-notes/
			If absolute path, stores at that exact location.
		read_enabled: Whether to read cached summaries (CLI override; not in config files)
		write_enabled: Whether to persist new summaries (CLI override; not in config files)
	"""

	type: str = "sqlite"
	name: str = "stored_lines"
	read_enabled: bool = True
	write_enabled: bool = True

	def __init__(
		self,
		type: str = "sqlite",
		name: str = "stored_lines",
		read_enabled: bool = True,
		write_enabled: bool = True,
		enabled: bool | None = None,
	):
		self.type = type
		self.name = name
		if enabled is not None:
			self.read_enabled = enabled
			self.write_enabled = enabled
		else:
			self.read_enabled = read_enabled
			self.write_enabled = write_enabled
		if self.type not in ("csv", "sqlite"):
			raise ValueError(f"Invalid database type: {self.type}")

	@property
	def enabled(self) -> bool:
		return self.read_enabled and self.write_enabled

	@enabled.setter
	def enabled(self, value: bool) -> None:
		self.read_enabled = value
		self.write_enabled = value


DEFAULT_EXCLUDE_CHANGE_TYPES = ("chore", "refactor", "ci", "style", "test")
DEFAULT_EXCLUDE_CHANGE_LABELS = ("skip-release-notes",)
DEFAULT_EXCLUDE_AUTHORS = (
	"mergify[bot]",
	"copilot-pull-request-reviewer[bot]",
	"coderabbitai[bot]",
	"dependabot[bot]",
	"cursor[bot]",
)


@dataclass
class FilterConfig:
	"""Changes and authors to leave out. An empty set disables a filter."""

	exclude_change_types: set[str] = field(default_factory=lambda: set(DEFAULT_EXCLUDE_CHANGE_TYPES))
	exclude_change_labels: set[str] = field(default_factory=lambda: set(DEFAULT_EXCLUDE_CHANGE_LABELS))
	exclude_authors: set[str] = field(default_factory=lambda: set(DEFAULT_EXCLUDE_AUTHORS))


# Keys are matched against the conventional scope and the PR labels, case-insensitive.
# Several keys can share a heading. Areas appear in the order of their first heading.
ERPNEXT_AREA_HEADINGS = {
	"accounts": "Accounts",
	"accounting": "Accounts",
	"selling": "Selling",
	"sales": "Selling",
	"pos": "Point of Sale",
	"buying": "Buying",
	"purchase": "Buying",
	"stock": "Stock",
	"manufacturing": "Manufacturing",
	"subcontracting": "Subcontracting",
	"subcontracting inward": "Subcontracting",
	"assets": "Assets",
	"asset": "Assets",
	"projects": "Projects",
	"project": "Projects",
	"project-management": "Projects",
	"crm": "CRM",
	"quality": "Quality",
	"regional": "Regional",
	"setup": "Setup",
}

# Scopes and labels mean different things in different repos, so each repo has its own areas.
DEFAULT_REPO_AREA_HEADINGS = {"frappe/erpnext": ERPNEXT_AREA_HEADINGS}


@dataclass
class GroupingConfig:
	"""Configuration for grouping release notes output.

	`group_by_area` takes precedence over `group_by_type`.
	"""

	group_by_type: bool = True
	group_by_area: bool = False
	# "owner/repo" -> {scope or label: area heading}. Replaces the defaults per repo.
	repo_area_headings: dict[str, dict[str, str]] = field(default_factory=dict)
	general_heading: str = "General"
	type_headings: dict[str, str] = field(
		default_factory=lambda: {
			"feat": "Features",
			"fix": "Bug Fixes",
			"perf": "Performance Improvements",
			"docs": "Documentation",
			"refactor": "Code Refactoring",
			"test": "Tests",
			"build": "Build System",
			"ci": "CI/CD",
			"chore": "Chores",
			"style": "Style",
			"revert": "Reverts",
		}
	)
	other_heading: str = "Other Changes"
	breaking_changes_heading: str = "Breaking Changes"

	def get_heading(self, type_name: str | None) -> str:
		"""Get the section heading for a given type."""
		if not type_name:
			return self.other_heading
		return self.type_headings.get(type_name, self.other_heading)

	def get_area_headings(self, repo: str) -> dict[str, str]:
		"""Return the areas of a repo ("owner/repo"). A repo without areas gets none."""
		all_repo_headings = {**DEFAULT_REPO_AREA_HEADINGS, **self.repo_area_headings}
		# GitHub repo names are case-insensitive
		repo_headings = {name.lower(): headings for name, headings in all_repo_headings.items()}
		return repo_headings.get(repo.lower(), {})

	def get_area_heading(self, repo: str, scope: str | None, labels: set[str] | None) -> str:
		"""Pick one area per change.

		The scope wins, because the author chose it. Labels are often set by changed files,
		so they only count when they point to exactly one area. Everything else is general.
		"""
		headings = {key.lower(): heading for key, heading in self.get_area_headings(repo).items()}
		if scope in headings:
			return headings[scope]

		label_areas = {headings[label.lower()] for label in labels or () if label.lower() in headings}
		if len(label_areas) == 1:
			return label_areas.pop()

		return self.general_heading


def _get_preset_path(preset: PromptPreset) -> Path:
	valid_presets = get_args(PromptPreset)
	if preset not in valid_presets:
		raise ValueError(f"Unknown prompt preset '{preset}'. Valid presets: {', '.join(valid_presets)}")

	package_dir = Path(__file__).parent.parent
	return package_dir / "prompts" / f"{preset}.txt"


# "{model}" is replaced with the name of the model
DEFAULT_AI_NOTE = (
	"For these release notes, we used [Pretty Release Notes](https://github.com/barredterra/pretty_release_notes) "
	"with an LLM ({model}) to review and summarise the code changes, along with the associated issue and PR "
	"descriptions. The summaries may contain typical errors and inaccuracies."
)


@dataclass(init=False)
class ReleaseNotesConfig:
	github: GitHubConfig
	llm: LLMConfig
	database: DatabaseConfig = field(default_factory=DatabaseConfig)
	filters: FilterConfig = field(default_factory=FilterConfig)
	grouping: GroupingConfig = field(default_factory=GroupingConfig)
	prompt_path: Path | None = None
	force_use_commits: bool = False
	prompt: str | None = None
	prompt_preset: PromptPreset = "default"
	ai_note: str = DEFAULT_AI_NOTE

	def __init__(
		self,
		github: GitHubConfig,
		llm: LLMConfig | None = None,
		openai: LLMConfig | None = None,
		database: DatabaseConfig | None = None,
		filters: FilterConfig | None = None,
		grouping: GroupingConfig | None = None,
		prompt_path: Path | None = None,
		force_use_commits: bool = False,
		prompt: str | None = None,
		prompt_preset: PromptPreset = "default",
		ai_note: str = DEFAULT_AI_NOTE,
	):
		if llm is not None and openai is not None and llm != openai:
			raise ValueError("Pass either llm or openai configuration, not both")

		resolved_llm = llm or openai
		if resolved_llm is None:
			raise ValueError("LLM configuration is required")

		self.github = github
		self.llm = resolved_llm
		self.database = database if database is not None else DatabaseConfig()
		self.filters = filters if filters is not None else FilterConfig()
		self.grouping = grouping if grouping is not None else GroupingConfig()
		_get_preset_path(prompt_preset)  # reject an unknown preset now, not when the prompt is read
		self.prompt = prompt
		self.prompt_path = prompt_path
		self.prompt_preset = prompt_preset
		self.force_use_commits = force_use_commits
		self.ai_note = ai_note

	def get_prompt(self) -> str:
		"""Return the prompt text. `prompt` wins over `prompt_path`, which wins over `prompt_preset`."""
		if self.prompt is not None:
			return self.prompt

		path = self.prompt_path or _get_preset_path(self.prompt_preset)
		return path.read_text()

	@property
	def openai(self) -> LLMConfig:
		"""Backward-compatible alias for llm configuration."""
		return self.llm

	@openai.setter
	def openai(self, value: LLMConfig) -> None:
		self.llm = value
