import os
import tomllib
import warnings
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import fields
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

from ..llm import DEFAULT_MODEL, normalize_reasoning_effort
from .config import (
	DEFAULT_AI_NOTE,
	DatabaseConfig,
	FilterConfig,
	GitHubConfig,
	GroupingConfig,
	LLMConfig,
	ReleaseNotesConfig,
)


class ConfigLoader(ABC):
	@abstractmethod
	def load(self) -> ReleaseNotesConfig:
		"""Load configuration from source."""
		pass


class DictConfigLoader(ConfigLoader):
	"""Load from dictionary. Deprecated: use `ReleaseNotesConfig` or `ReleaseNotesBuilder`."""

	def __init__(self, config_dict: dict[str, Any]):
		warnings.warn(
			"DictConfigLoader is deprecated. Use ReleaseNotesConfig or ReleaseNotesBuilder instead.",
			DeprecationWarning,
			stacklevel=2,
		)
		self.config_dict = config_dict

	def load(self) -> ReleaseNotesConfig:
		llm_api_key = self.config_dict.get("llm_api_key", self.config_dict.get("openai_api_key"))
		if llm_api_key is None:
			raise KeyError("llm_api_key")

		return ReleaseNotesConfig(
			github=GitHubConfig(
				token=self.config_dict["github_token"],
				owner=self.config_dict.get("github_owner"),
			),
			llm=LLMConfig(
				api_key=llm_api_key,
				model=self.config_dict.get("llm_model", self.config_dict.get("openai_model", DEFAULT_MODEL)),
				max_patch_size=self.config_dict.get("max_patch_size", 10000),
				reasoning_effort=self.config_dict.get(
					"llm_reasoning_effort",
					self.config_dict.get(
						"openai_reasoning_effort",
						self.config_dict.get("reasoning_effort"),
					),
				),
			),
			database=DatabaseConfig(
				type=self.config_dict.get("db_type", "sqlite"),
				name=self.config_dict.get("db_name", "stored_lines"),
				enabled=self.config_dict.get("use_db", True),
			),
			filters=_get_filter_config(
				exclude_change_types=self.config_dict.get("exclude_types"),
				exclude_change_labels=self.config_dict.get("exclude_labels"),
				exclude_authors=self.config_dict.get("exclude_authors"),
			),
			grouping=_get_grouping_config(self.config_dict),
			prompt=self.config_dict.get("prompt"),
			prompt_path=Path(self.config_dict["prompt_path"]) if "prompt_path" in self.config_dict else None,
			prompt_preset=self.config_dict.get("prompt_preset", "default"),
			force_use_commits=self.config_dict.get("force_use_commits", False),
		)


class EnvConfigLoader(ConfigLoader):
	"""Load from .env file. Deprecated: use `TomlConfigLoader`."""

	def __init__(self, env_path: str = ".env"):
		warnings.warn(
			"EnvConfigLoader is deprecated. Use TomlConfigLoader instead. "
			"It reads GH_TOKEN and LLM_API_KEY from the environment.",
			DeprecationWarning,
			stacklevel=2,
		)
		self.env_path = env_path

	def load(self) -> ReleaseNotesConfig:
		config = dotenv_values(self.env_path)

		# Required fields
		github_token = config["GH_TOKEN"]
		llm_key = config.get("LLM_API_KEY") or config.get("OPENAI_API_KEY")

		# Ensure github_token and llm_key are not None
		if github_token is None:
			raise ValueError("GH_TOKEN is required in .env file")
		if llm_key is None:
			raise ValueError("LLM_API_KEY is required in .env file")

		return ReleaseNotesConfig(
			github=GitHubConfig(token=github_token, owner=config.get("DEFAULT_OWNER")),
			llm=LLMConfig(
				api_key=llm_key,
				model=config.get("LLM_MODEL") or config.get("OPENAI_MODEL") or DEFAULT_MODEL,
				max_patch_size=int(config.get("MAX_PATCH_SIZE") or "10000"),
				reasoning_effort=normalize_reasoning_effort(
					config.get("LLM_REASONING_EFFORT") or config.get("OPENAI_REASONING_EFFORT")
				),
			),
			database=DatabaseConfig(
				type=config.get("DB_TYPE") or "sqlite",
				name=config.get("DB_NAME") or "stored_lines",
				enabled=True,
			),
			filters=_get_filter_config(
				exclude_change_types=self._parse_set(config.get("EXCLUDE_PR_TYPES")),
				exclude_change_labels=self._parse_set(config.get("EXCLUDE_PR_LABELS")),
				exclude_authors=self._parse_set(config.get("EXCLUDE_AUTHORS")),
			),
			grouping=GroupingConfig(
				group_by_type=(config.get("GROUP_BY_TYPE") or "true").lower() == "true",
			),
			prompt_path=(
				Path(config["PROMPT_PATH"]) if "PROMPT_PATH" in config and config["PROMPT_PATH"] is not None else None
			),
			force_use_commits=(config.get("FORCE_USE_COMMITS") or "false").lower() == "true",
		)

	def _parse_set(self, value: str | None) -> set[str] | None:
		if value is None:
			return None
		return set(value.split(",")) if value else set()


class TomlConfigLoader(ConfigLoader):
	"""Load from TOML file (default config format).

	The environment variables GH_TOKEN and LLM_API_KEY win over the file.
	If both are set, the default config file is optional.
	"""

	DEFAULT_CONFIG_PATH = Path.home() / ".pretty-release-notes" / "config.toml"

	def __init__(self, config_path: Path | str | None = None):
		"""Initialize TOML config loader.

		Args:
			config_path: Path to config file. If None, uses DEFAULT_CONFIG_PATH.
		"""
		self.is_default_path = config_path is None
		if config_path is None:
			self.config_path = self.DEFAULT_CONFIG_PATH
		else:
			self.config_path = Path(config_path)

	def load(self) -> ReleaseNotesConfig:
		"""Load configuration from TOML file.

		Raises:
			FileNotFoundError: If config file doesn't exist and is required
			ValueError: If the file is not valid TOML, or required fields are missing or invalid
		"""
		# CI systems pass an unset secret as an empty string, and secrets often end with a newline
		env_github_token = os.environ.get("GH_TOKEN", "").strip()
		env_llm_key = os.environ.get("LLM_API_KEY", "").strip()

		if self.config_path.exists():
			config = self._read_file()
		elif not self.is_default_path:
			raise FileNotFoundError(f"Config file not found at {self.config_path}.")
		elif env_github_token and env_llm_key:
			config = {}
		else:
			raise FileNotFoundError(
				f"Config file not found at {self.config_path}. "
				"Run `pretty-release-notes setup` to create it, "
				"or set the environment variables GH_TOKEN and LLM_API_KEY."
			)

		# Extract nested sections with defaults
		github_config = config.get("github", {})
		llm_config = {**config.get("openai", {}), **config.get("llm", {})}
		database_config = config.get("database", {})
		filters_config = config.get("filters", {})
		grouping_config = config.get("grouping", {})

		# Required fields
		github_token = env_github_token or github_config.get("token")
		llm_key = env_llm_key or llm_config.get("api_key")

		if not github_token:
			raise ValueError("github.token is required in config file, or set GH_TOKEN")
		if not llm_key:
			raise ValueError("llm.api_key is required in config file, or set LLM_API_KEY")

		return ReleaseNotesConfig(
			github=GitHubConfig(
				token=github_token,
				owner=github_config.get("owner"),
			),
			llm=LLMConfig(
				api_key=llm_key,
				model=llm_config.get("model", DEFAULT_MODEL),
				max_patch_size=llm_config.get("max_patch_size", 10000),
				reasoning_effort=llm_config.get("reasoning_effort"),
			),
			database=DatabaseConfig(
				type=database_config.get("type", "sqlite"),
				name=database_config.get("name", "stored_lines"),
				enabled=database_config.get("enabled", True),
			),
			filters=_get_filter_config(
				exclude_change_types=filters_config.get("exclude_change_types"),
				exclude_change_labels=filters_config.get("exclude_change_labels"),
				exclude_authors=filters_config.get("exclude_authors"),
			),
			grouping=_get_grouping_config(grouping_config),
			prompt_path=Path(config["prompt_path"]) if "prompt_path" in config else None,
			prompt_preset=config.get("prompt_preset", "default"),
			force_use_commits=config.get("force_use_commits", False),
			ai_note=config.get("ai_note", DEFAULT_AI_NOTE),
		)

	def _read_file(self) -> dict[str, Any]:
		with open(self.config_path, "rb") as f:
			try:
				return tomllib.load(f)
			except tomllib.TOMLDecodeError as e:
				raise ValueError(f"Invalid TOML in {self.config_path}: {e}") from e


def _get_filter_config(**filters: Iterable[str] | None) -> FilterConfig:
	"""Build a FilterConfig from the filters that are set. Filters that are None keep their defaults."""
	return FilterConfig(**{key: set(value) for key, value in filters.items() if value is not None})


def _get_grouping_config(values: dict[str, Any]) -> GroupingConfig:
	"""Build a GroupingConfig from the grouping keys that are set. Unset keys keep their defaults."""
	if "area_headings" in values:
		raise ValueError(
			'grouping.area_headings was replaced by per-repo tables, like [grouping.repo_area_headings."owner/repo"]'
		)

	grouping_keys = {field.name for field in fields(GroupingConfig)}
	return GroupingConfig(**{key: value for key, value in values.items() if key in grouping_keys})
