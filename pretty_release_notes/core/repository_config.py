"""The config file that maintainers put into their repository to define the format of the release notes.

The operator of the tool does not control this file. So it can only contain the settings below:
nothing that reads local files, or changes the credentials, the model or the cache.
"""

import tomllib
from dataclasses import replace
from typing import Any, get_args

from .config import PromptPreset, ReleaseNotesConfig

REPOSITORY_CONFIG_PATH = ".github/pretty-release-notes.toml"
MAX_FILE_SIZE = 20_000  # bytes. The operator pays for the prompt with each change

# Each type has a description for the error message and a check
_STRING = ("a string", lambda value: isinstance(value, str))
_BOOLEAN = ("true or false", lambda value: isinstance(value, bool))
_STRING_LIST = ("a list of strings", lambda value: isinstance(value, list) and all(isinstance(v, str) for v in value))
_STRING_TABLE = (
	"a table of strings",
	lambda value: isinstance(value, dict) and all(isinstance(v, str) for v in value.values()),
)
_PRESET = (f"one of: {', '.join(get_args(PromptPreset))}", lambda value: value in get_args(PromptPreset))

_ALLOWED_SETTINGS: dict[str, Any] = {
	"prompt": _STRING,
	"prompt_preset": _PRESET,
	"force_use_commits": _BOOLEAN,
	"ai_note": _STRING,
	"filters": {
		"exclude_change_types": _STRING_LIST,
		"exclude_change_labels": _STRING_LIST,
		"exclude_authors": _STRING_LIST,
	},
	"grouping": {
		"group_by_type": _BOOLEAN,
		"group_by_area": _BOOLEAN,
		"area_headings": _STRING_TABLE,
		"general_heading": _STRING,
		"type_headings": _STRING_TABLE,
		"other_heading": _STRING,
		"breaking_changes_heading": _STRING,
	},
}


class RepositoryConfigError(ValueError):
	"""The config file in the repository is not valid."""


def parse_repository_config(content: bytes, repo: str) -> dict[str, Any]:
	"""Return the settings from the file of a repository ("owner/repo"), for `override_format()`."""
	try:
		if len(content) > MAX_FILE_SIZE:
			raise ValueError(f"The file is larger than {MAX_FILE_SIZE} bytes")

		settings = tomllib.loads(content.decode())
		_check_settings(settings, _ALLOWED_SETTINGS)
		if "prompt" in settings and "prompt_preset" in settings:
			raise ValueError("Use either prompt or prompt_preset, not both")
	except (ValueError, RecursionError) as e:  # includes invalid TOML and invalid UTF-8
		raise RepositoryConfigError(f"Invalid {REPOSITORY_CONFIG_PATH} in {repo}: {e}") from e

	grouping = settings.get("grouping", {})
	if "area_headings" in grouping:
		grouping["repo_area_headings"] = {repo: grouping.pop("area_headings")}

	return settings


def _check_settings(settings: dict[str, Any], allowed: dict[str, Any], section: str = "") -> None:
	for key, value in settings.items():
		name = f"{section}{key}"
		if key not in allowed:
			# The key can contain any character. repr() keeps the message in one line
			raise ValueError(f"The setting {name!r} is not allowed in this file")

		if isinstance(allowed[key], dict):
			if not isinstance(value, dict):
				raise ValueError(f"{name} must be a table")
			_check_settings(value, allowed[key], f"{name}.")
			continue

		description, is_valid = allowed[key]
		if not is_valid(value):
			raise ValueError(f"{name} must be {description}")


def override_format(config: ReleaseNotesConfig, settings: dict[str, Any]) -> ReleaseNotesConfig:
	"""Return a copy of the config in which the settings win. The given config does not change.

	The settings come from the file of a repository or from the command line. They have the structure of
	`config.toml`. A setting that is missing keeps its value from the config.
	"""
	top_level = {key: value for key, value in settings.items() if key not in ("filters", "grouping")}
	if "prompt" in settings or "prompt_preset" in settings:
		# A prompt from the config must not win over a preset from the settings
		top_level = {"prompt": None, "prompt_path": None, **top_level}

	filters = {key: set(value) for key, value in settings.get("filters", {}).items()}

	grouping = settings.get("grouping", {})
	if grouping.get("group_by_type"):
		# Areas win over types, but not if only the config asks for areas
		grouping = {"group_by_area": False, **grouping}

	return replace(
		config,
		filters=replace(config.filters, **filters),
		grouping=replace(config.grouping, **grouping),
		**top_level,
	)
