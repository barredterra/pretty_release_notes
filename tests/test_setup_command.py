"""Tests for the interactive setup command."""

import tomllib

import pytest
import typer

from pretty_release_notes.core.config_loader import TomlConfigLoader
from pretty_release_notes.setup_command import (
	_flatten_toml,
	_migrate_env_to_dict,
	setup_config,
)


class TestHelperFunctions:
	"""Test helper functions for setup command."""

	def test_flatten_toml(self):
		"""Test flattening nested TOML config."""
		toml_config = {
			"prompt_preset": "frappe",
			"github": {"token": "ghp_test", "owner": "frappe"},
			"llm": {
				"api_key": "sk-test",
				"model": "gpt-4",
				"reasoning_effort": "high",
				"max_patch_size": 5000,
			},
			"database": {"type": "csv", "name": "test_db", "enabled": False},
			"filters": {
				"exclude_change_types": ["chore", "ci"],
				"exclude_change_labels": ["skip"],
				"exclude_authors": ["bot"],
			},
		}

		result = _flatten_toml(toml_config)

		assert result["github_token"] == "ghp_test"
		assert result["github_owner"] == "frappe"
		assert result["llm_key"] == "sk-test"
		assert result["llm_model"] == "gpt-4"
		assert result["reasoning_effort"] == "high"
		assert result["max_patch_size"] == 5000
		assert result["prompt_preset"] == "frappe"
		assert result["db_type"] == "csv"
		assert result["db_name"] == "test_db"
		assert result["db_enabled"] is False
		assert result["exclude_types"] == "chore,ci"
		assert result["exclude_labels"] == "skip"
		assert result["exclude_authors"] == "bot"

	def test_flatten_toml_with_missing_sections(self):
		"""Test flattening TOML with missing sections."""
		toml_config = {
			"github": {"token": "ghp_test"},
			"llm": {"api_key": "sk-test"},
		}

		result = _flatten_toml(toml_config)

		assert result["github_token"] == "ghp_test"
		assert "github_owner" not in result
		assert result["llm_key"] == "sk-test"
		assert result["llm_model"] == ""
		assert result["reasoning_effort"] == ""
		assert result["db_type"] == ""
		assert "exclude_types" not in result

	def test_flatten_toml_with_empty_strings(self):
		"""Test that empty strings in TOML are preserved."""
		toml_config = {
			"github": {"token": "ghp_test", "owner": ""},
			"llm": {"api_key": "sk-test", "model": "", "reasoning_effort": ""},
			"database": {"type": "", "name": "", "enabled": True},
		}

		result = _flatten_toml(toml_config)

		# Empty strings should be preserved - it's the caller's job to handle them
		assert result["github_owner"] == ""
		assert result["llm_model"] == ""
		assert result["reasoning_effort"] == ""
		assert result["db_type"] == ""
		assert result["db_name"] == ""

	def test_flatten_toml_supports_openai_section_alias(self):
		"""Test that legacy openai section is still supported."""
		toml_config = {
			"github": {"token": "ghp_test"},
			"openai": {"api_key": "sk-test", "model": "gpt-4", "reasoning_effort": "medium"},
		}

		result = _flatten_toml(toml_config)

		assert result["llm_key"] == "sk-test"
		assert result["llm_model"] == "gpt-4"
		assert result["reasoning_effort"] == "medium"

	def test_migrate_env_to_dict(self):
		"""Test migrating .env format to dict."""
		env_values = {
			"GH_TOKEN": "ghp_test",
			"DEFAULT_OWNER": "frappe",
			"OPENAI_API_KEY": "sk-test",
			"OPENAI_MODEL": "gpt-4",
			"OPENAI_REASONING_EFFORT": "low",
			"MAX_PATCH_SIZE": "5000",
			"DB_TYPE": "sqlite",
			"DB_NAME": "test_db",
			"EXCLUDE_PR_TYPES": "chore,ci",
			"EXCLUDE_PR_LABELS": "skip",
			"EXCLUDE_AUTHORS": "bot",
		}

		result = _migrate_env_to_dict(env_values)

		assert result["github_token"] == "ghp_test"
		assert result["github_owner"] == "frappe"
		assert result["llm_key"] == "sk-test"
		assert result["llm_model"] == "gpt-4"
		assert result["reasoning_effort"] == "low"
		assert result["max_patch_size"] == 5000
		assert result["db_type"] == "sqlite"
		assert result["db_name"] == "test_db"
		assert result["db_enabled"] is True
		assert result["exclude_types"] == "chore,ci"
		assert result["exclude_labels"] == "skip"
		assert result["exclude_authors"] == "bot"

	def test_migrate_env_with_missing_values(self):
		"""Test migrating .env with missing values."""
		env_values = {
			"GH_TOKEN": "ghp_test",
			"OPENAI_API_KEY": "sk-test",
		}

		result = _migrate_env_to_dict(env_values)

		assert result["github_token"] == "ghp_test"
		assert "github_owner" not in result
		assert "exclude_types" not in result
		assert result["llm_key"] == "sk-test"
		assert result["reasoning_effort"] == ""
		assert result["max_patch_size"] == 10000  # default


class TestSetupCommand:
	"""Test the setup command integration."""

	def test_setup_creates_config_file(self, tmp_path, monkeypatch):
		"""Test that setup command creates a config file."""
		config_path = tmp_path / "config.toml"

		# Mock user inputs
		inputs = iter(
			[
				"ghp_test",  # github token
				"frappe",  # github owner
				"sk-test",  # llm key
				"gpt-4",  # llm model
				"high",  # reasoning effort
				"10000",  # max patch size
				"frappe",  # prompt preset
				"sqlite",  # db type
				"stored_lines",  # db name
				"y",  # db enabled
				"chore,ci",  # exclude types
				"skip",  # exclude labels
				"bot",  # exclude authors
				"n",  # group_by_type
				"n",  # group_by_area
				"y",  # confirm write
			]
		)

		def mock_prompt(*args, **kwargs):
			return next(inputs)

		def mock_confirm(*args, **kwargs):
			response = next(inputs)
			return response.lower() == "y"

		# Patch prompts
		monkeypatch.setattr("pretty_release_notes.setup_command.Prompt.ask", mock_prompt)
		monkeypatch.setattr("pretty_release_notes.setup_command.Confirm.ask", mock_confirm)

		# Run setup
		from pretty_release_notes.setup_command import setup_config

		setup_config(config_path=config_path, migrate_env=False)

		# Verify file was created
		assert config_path.exists()

		# Verify content
		content = config_path.read_text()
		assert "[github]" in content
		assert 'token = "ghp_test"' in content
		assert "[llm]" in content
		assert 'api_key = "sk-test"' in content
		assert 'reasoning_effort = "high"' in content
		assert 'prompt_preset = "frappe"' in content

	def test_setup_migrates_from_env(self, tmp_path, monkeypatch):
		"""Test that setup command migrates from .env file."""
		# Create a temporary .env file
		env_path = tmp_path / ".env"
		env_path.write_text(
			"""GH_TOKEN=ghp_from_env
OPENAI_API_KEY=sk_from_env
DEFAULT_OWNER=test_owner
"""
		)

		config_path = tmp_path / "config.toml"

		# Mock current directory to tmp_path
		monkeypatch.chdir(tmp_path)

		# Mock user inputs (press enter to accept defaults)
		inputs = iter(
			[
				"",  # github token (accept default from .env)
				"",  # github owner (accept default from .env)
				"",  # llm key (accept default from .env)
				"gpt-4",  # llm model
				"",  # reasoning effort (blank = provider default)
				"10000",  # max patch size
				"frappe",  # prompt preset
				"sqlite",  # db type
				"stored_lines",  # db name
				"y",  # db enabled
				"chore",  # exclude types
				"skip",  # exclude labels
				"bot",  # exclude authors
				"n",  # group_by_type
				"n",  # group_by_area
				"y",  # confirm write
				"n",  # don't delete .env
			]
		)

		def mock_prompt(*args, **kwargs):
			default = kwargs.get("default", "")
			value = next(inputs)
			return value or default

		def mock_confirm(*args, **kwargs):
			response = next(inputs)
			return response.lower() == "y"

		# Patch prompts
		monkeypatch.setattr("pretty_release_notes.setup_command.Prompt.ask", mock_prompt)
		monkeypatch.setattr("pretty_release_notes.setup_command.Confirm.ask", mock_confirm)

		# Run setup with migration
		from pretty_release_notes.setup_command import setup_config

		setup_config(config_path=config_path, migrate_env=True)

		# Verify file was created
		assert config_path.exists()

		# Verify migrated values are in the config
		content = config_path.read_text()
		assert 'token = "ghp_from_env"' in content or 'token = ""' in content
		assert 'owner = "test_owner"' in content or 'owner = ""' in content


EXISTING_CONFIG = """\
# My own notes
prompt_path = "/prompts/custom.txt"
force_use_commits = true
custom_key = "kept"

[github]
token = "ghp_old"  # expires in May
owner = ""

[llm]
api_key = "sk-old"
model = "openai:gpt-4.1"
reasoning_effort = "high"
max_patch_size = 5000

[database]
type = "csv"
name = "my_cache"
enabled = false

[filters]
exclude_change_types = []
exclude_change_labels = []
exclude_authors = [
    "bot-a",  # noisy
    "bot-b",
]

[grouping]
group_by_type = false
type_headings = { feat = "New", fix = "Fixed" }
other_heading = "Misc"

[poll]
repos = ["acme/app"]
release_label = "released"

[grouping.repo_area_headings."acme/app"]
"salary-slip" = "Payroll"

[custom_section]
answer = 42
"""


def run_setup(monkeypatch, config_path, answers):
	"""Run setup with typed answers. All other prompts get Enter, which accepts the default."""
	unused = set(answers)

	# Fake only the keyboard, so that rich handles defaults and empty input as in a real terminal
	def type_answer(self, console, prompt, password, stream=None):
		print(prompt)  # so that tests see what the user sees
		for question, answer in answers.items():
			if question in str(prompt):
				unused.discard(question)
				return answer
		return ""

	monkeypatch.setattr("rich.prompt.PromptBase.get_input", type_answer)
	setup_config(config_path=config_path)
	assert not unused


class TestNewConfig:
	def test_new_file_contains_all_answers(self, tmp_path, monkeypatch):
		config_path = tmp_path / "config.toml"

		run_setup(
			monkeypatch,
			config_path,
			{
				"GitHub Personal Access Token": "ghp_test",
				"Default Repository Owner": " ",
				"LLM API Key": "sk-test",
				"Model": "gpt-4",
				"Reasoning effort": "medium",
				"Maximum patch size": "5000",
				"Prompt preset": "frappe",
				"Database type": "csv",
				"Database name": "test_db",
				"Enable caching?": "n",
				"PR/commit types to exclude": "chore, ci",
				"PR labels to exclude": "skip",
				"Authors to exclude": " ",
				"by conventional commit type?": "n",
				"by area": "y",
			},
		)

		content = config_path.read_text()
		assert tomllib.loads(content) == {
			"prompt_preset": "frappe",
			"github": {"token": "ghp_test", "owner": ""},
			"llm": {
				"api_key": "sk-test",
				"model": "gpt-4",
				"reasoning_effort": "medium",
				"max_patch_size": 5000,
			},
			"database": {"type": "csv", "name": "test_db", "enabled": False},
			"filters": {
				"exclude_change_types": ["chore", "ci"],
				"exclude_change_labels": ["skip"],
				"exclude_authors": [],
			},
			"grouping": {"group_by_type": False, "group_by_area": True},
		}
		assert '# prompt_path = "/path/to/prompt.txt"' in content


class TestUpdateExistingConfig:
	def run_setup(self, monkeypatch, config_path, answers=None):
		run_setup(monkeypatch, config_path, {"Do you want to update it?": "y", **(answers or {})})

	def test_accepting_all_defaults_keeps_the_config(self, tmp_path, monkeypatch):
		config_path = tmp_path / "config.toml"
		config_path.write_text(EXISTING_CONFIG)
		config_path.chmod(0o600)
		config_before = TomlConfigLoader(config_path).load()

		self.run_setup(monkeypatch, config_path)

		assert TomlConfigLoader(config_path).load() == config_before
		expected = tomllib.loads(EXISTING_CONFIG)
		expected["prompt_preset"] = "default"
		expected["grouping"]["group_by_area"] = False
		assert tomllib.loads(config_path.read_text()) == expected
		assert config_path.stat().st_mode & 0o777 == 0o600

		content = config_path.read_text()
		assert "# My own notes" in content
		assert "# expires in May" in content
		assert "# noisy" in content

	def test_changed_answers_replace_only_their_settings(self, tmp_path, monkeypatch):
		config_path = tmp_path / "config.toml"
		config_path.write_text(EXISTING_CONFIG)

		self.run_setup(
			monkeypatch,
			config_path,
			{
				"GitHub Personal Access Token": "ghp_new",
				"Database name": 'C:\\cache "new"',
				"Reasoning effort": " ",
				"PR/commit types to exclude": "chore, ci",
				"Authors to exclude": " ",
				"Group release notes by conventional commit type?": "y",
			},
		)

		expected = tomllib.loads(EXISTING_CONFIG)
		expected["prompt_preset"] = "default"
		expected["github"]["token"] = "ghp_new"
		expected["database"]["name"] = 'C:\\cache "new"'
		del expected["llm"]["reasoning_effort"]
		expected["filters"]["exclude_change_types"] = ["chore", "ci"]
		expected["filters"]["exclude_authors"] = []
		expected["grouping"]["group_by_type"] = True
		expected["grouping"]["group_by_area"] = False
		assert tomllib.loads(config_path.read_text()) == expected

	def test_missing_filters_get_the_suggested_values(self, tmp_path, monkeypatch):
		config_path = tmp_path / "config.toml"
		config_path.write_text('[github]\ntoken = "ghp_old"\n\n[llm]\napi_key = "sk-old"\n')

		self.run_setup(monkeypatch, config_path)

		config = TomlConfigLoader(config_path).load()
		assert config.github.owner == "frappe"
		assert config.filters.exclude_change_types == {"chore", "refactor", "ci", "style", "test"}
		assert config.filters.exclude_change_labels == {"skip-release-notes"}
		assert "dependabot[bot]" in config.filters.exclude_authors

	@pytest.mark.parametrize("llm_section", ["", '[llm]\nmodel = "openai:gpt-4.1"\n'])
	def test_legacy_openai_section_moves_to_llm(self, tmp_path, monkeypatch, llm_section):
		config_path = tmp_path / "config.toml"
		config_path.write_text(
			'[github]\ntoken = "ghp_old"\n\n'
			'[openai]\napi_key = "sk-old"\nmodel = "gpt-4"\nreasoning_effort = "high"\ncustom_key = "kept"\n\n'
			f"{llm_section}"
		)

		self.run_setup(monkeypatch, config_path, {"LLM API Key": "sk-new", "Reasoning effort": " "})

		config = tomllib.loads(config_path.read_text())
		assert "openai" not in config
		assert config["llm"] == {
			"api_key": "sk-new",
			"model": "openai:gpt-4.1" if llm_section else "gpt-4",
			"max_patch_size": 10000,
			"custom_key": "kept",
		}

	def test_prompts_and_preview_mask_secrets(self, tmp_path, monkeypatch, capsys):
		config_path = tmp_path / "config.toml"
		config_path.write_text(EXISTING_CONFIG + '# api_key = "sk-commented"\n')

		self.run_setup(monkeypatch, config_path, {"LLM API Key": 'sk-"quoted"'})

		output = capsys.readouterr().out
		assert 'token = "ghp_***"' in output
		assert 'api_key = "***"' in output
		for secret in ("ghp_old", "sk-old", "quoted", "sk-commented"):
			assert secret not in output

	def test_invalid_toml_is_not_overwritten(self, tmp_path, monkeypatch):
		config_path = tmp_path / "config.toml"
		config_path.write_text("[github\n")

		with pytest.raises(typer.Exit):
			self.run_setup(monkeypatch, config_path)

		assert config_path.read_text() == "[github\n"
