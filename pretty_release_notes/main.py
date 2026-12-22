#!/usr/bin/env python
"""Pretty Release Notes CLI."""

import time
from pathlib import Path
from typing import Annotated, Any

import typer
from requests import RequestException

from .adapters.cli_progress import CLIProgressReporter
from .core.config import PromptPreset, ReleaseNotesConfig
from .core.config_loader import TomlConfigLoader
from .core.repository_config import RepositoryConfigError
from .generator import IncompleteReleaseNotesError, ReleaseNotesGenerator
from .github_client import GitHubClient
from .labeler import label_release
from .llm import SUPPORTED_REASONING_EFFORTS, format_model_name, normalize_reasoning_effort
from .poll import load_poll_config, poll
from .setup_command import setup_config
from .ui import CLI, CONFIG_ERRORS, exit_on_error

app = typer.Typer(
	help="Transform GitHub release notes with AI",
	invoke_without_command=True,
	no_args_is_help=True,
	pretty_exceptions_show_locals=False,  # local variables contain secrets
)

# Options of `generate` and `preview`
PromptPathOption = Annotated[
	Path | None, typer.Option("--prompt-path", help="Path to a custom prompt file. Wins over --prompt-preset")
]
PromptPresetOption = Annotated[
	PromptPreset | None, typer.Option("--prompt-preset", help="Built-in prompt to use for this run")
]
ModelOption = Annotated[str | None, typer.Option("--model", help="LLM model for this run, for example openai:gpt-4.1")]
ReasoningEffortOption = Annotated[
	str | None,
	typer.Option(
		"--reasoning-effort",
		help=f"Override reasoning effort for this run. Supported values: {', '.join(SUPPORTED_REASONING_EFFORTS)}",
	),
]


def _get_owner_and_name(repo: str, owner: str | None, default_owner: str | None) -> tuple[str, str]:
	"""Accept "owner/repo", or "repo" with an owner from the command line or the config."""
	if "/" in repo:
		if owner:
			raise ValueError(f"Use either {repo} or --owner {owner}, not both")
		repo_owner, repo_name = repo.split("/", 1)
	else:
		repo_owner, repo_name = owner or default_owner or "", repo

	if not repo_owner or not repo_name or "/" in repo_name:
		raise ValueError(f"Invalid repository '{repo}'. Use owner/repo, --owner, or [github] owner in the config file")
	return repo_owner, repo_name


def _load_config(
	config_path: Path | None,
	model: str | None,
	reasoning_effort: str | None,
) -> ReleaseNotesConfig:
	"""Load the config and override the LLM settings with the command line."""
	config = TomlConfigLoader(config_path).load()
	if model:
		config.llm.model = model
	if reasoning_effort is not None:
		config.llm.reasoning_effort = normalize_reasoning_effort(reasoning_effort)

	format_model_name(config.llm.model)  # reject an unknown provider now, not after all downloads
	return config


def _get_prompt_overrides(prompt_path: Path | None, prompt_preset: PromptPreset | None) -> dict[str, Any]:
	if prompt_path:
		return {"prompt": prompt_path.read_text()}
	if prompt_preset:
		return {"prompt_preset": prompt_preset}
	return {}


@app.callback()
def callback():
	"""Transform GitHub release notes with AI."""
	pass


@app.command()
def generate(
	repo: Annotated[str, typer.Argument(help="owner/repo, or only repo if the owner is configured")],
	tag: str,
	owner: str | None = None,
	previous_tag: str | None = None,
	no_database: Annotated[bool, typer.Option("--no-database", help="Skip cache reads and writes")] = False,
	no_db_read: Annotated[bool, typer.Option("--no-db-read", help="Skip reading cached summaries")] = False,
	no_db_write: Annotated[bool, typer.Option("--no-db-write", help="Skip writing new summaries to the cache")] = False,
	prompt_path: PromptPathOption = None,
	prompt_preset: PromptPresetOption = None,
	force_use_commits: Annotated[
		bool | None,
		typer.Option("--force-use-commits/--no-force-use-commits", help="Use commits even if there are PRs"),
	] = None,
	group_by_type: Annotated[
		bool | None, typer.Option("--group-by-type/--no-group-by-type", help="Group by conventional commit type")
	] = None,
	group_by_area: Annotated[
		bool | None,
		typer.Option(
			"--group-by-area/--no-group-by-area",
			help="Group by area, such as Accounts or Stock, and collapse large areas",
		),
	] = None,
	output: Annotated[
		Path | None,
		typer.Option("--output", help="Write the release notes to this file. Publish only if --yes is given too"),
	] = None,
	yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation and update release notes on GitHub"),
	config_path: Path | None = None,
	model: ModelOption = None,
	reasoning_effort: ReasoningEffortOption = None,
):
	"""Generate pretty release notes for a GitHub repository.

	Configuration is loaded from ~/.pretty-release-notes/config.toml by default.
	Use --config-path to specify a different location.
	The environment variables GH_TOKEN and LLM_API_KEY win over the file.
	If both are set, no config file is necessary.
	The repository can define the format in .github/pretty-release-notes.toml.
	That file wins over your config file, and the command line wins over both.
	"""
	start_time = time.time()

	cli = CLI()
	with exit_on_error(*CONFIG_ERRORS):
		config = _load_config(config_path, model, reasoning_effort)

		# Override with CLI arguments
		repo_owner, repo_name = _get_owner_and_name(repo, owner, config.github.owner)
		if no_database:
			config.database.enabled = False
		if no_db_read:
			config.database.read_enabled = False
		if no_db_write:
			config.database.write_enabled = False

		# These also win over the config file in the repository, so the generator applies them later
		format_overrides = _get_prompt_overrides(prompt_path, prompt_preset)
		if force_use_commits is not None:
			format_overrides["force_use_commits"] = force_use_commits
		grouping_flags = {"group_by_type": group_by_type, "group_by_area": group_by_area}
		format_overrides["grouping"] = {key: value for key, value in grouping_flags.items() if value is not None}

		generator = ReleaseNotesGenerator(config, CLIProgressReporter(cli), format_overrides=format_overrides)

	release = f"{repo_owner}/{repo_name} {tag}"
	incomplete_error: IncompleteReleaseNotesError | None = None
	with exit_on_error(RequestException, RepositoryConfigError, context=release):
		generator.initialize_repository(repo_owner, repo_name)
		try:
			notes = generator.generate(tag, previous_tag_name=previous_tag)
		except IncompleteReleaseNotesError as e:
			incomplete_error = e
			notes = e.notes

	cli.show_release_notes("New Release Notes", notes)
	end_time = time.time()
	cli.show_success(f"Generated release notes in {end_time - start_time:.2f} seconds total.")

	if output:
		with exit_on_error(OSError):
			output.write_text(notes, encoding="utf-8")

	if incomplete_error:
		cli.show_error(str(incomplete_error))
		if yes or output:
			cli.show_error("The release notes were not published. Run the command again to retry.")
			raise typer.Exit(code=1)
		confirmed = cli.confirm_update("The release notes are incomplete. Publish anyway?")
	elif output:
		confirmed = yes
	else:
		confirmed = yes or cli.confirm_update()

	if confirmed:
		with exit_on_error(RequestException, context=release):
			updated = generator.update_on_github(notes, tag)
		if not updated:
			raise typer.Exit(code=1)


@app.command()
def preview(
	repo: Annotated[str, typer.Argument(help="owner/repo, or only repo if the owner is configured")],
	pr_number: int,
	owner: str | None = None,
	prompt_path: PromptPathOption = None,
	prompt_preset: PromptPresetOption = None,
	config_path: Path | None = None,
	model: ModelOption = None,
	reasoning_effort: ReasoningEffortOption = None,
):
	"""Print the summary of one pull request, for example to tune a prompt.

	Does not use the cache or the filters, and does not change anything on GitHub.
	"""
	with exit_on_error(*CONFIG_ERRORS):
		config = _load_config(config_path, model, reasoning_effort)
		repo_owner, repo_name = _get_owner_and_name(repo, owner, config.github.owner)
		generator = ReleaseNotesGenerator(config, format_overrides=_get_prompt_overrides(prompt_path, prompt_preset))

	with exit_on_error(RequestException, RepositoryConfigError, context=f"{repo_owner}/{repo_name}#{pr_number}"):
		generator.initialize_repository(repo_owner, repo_name)
		line = generator.summarize_pr(pr_number)

	if line.error:
		error = " ".join(line.error.split())  # messages of LLM providers can have several lines
		typer.secho(error, fg=typer.colors.RED, err=True)
		raise typer.Exit(code=1)

	typer.echo(line.sentence)


@app.command()
def setup(
	config_path: Path | None = typer.Option(
		None,
		"--config-path",
		help="Path to config file (default: ~/.pretty-release-notes/config.toml)",
	),
	migrate_env: bool = typer.Option(
		False,
		"--migrate-env",
		help="Attempt to read and migrate values from .env file",
	),
) -> None:
	"""Interactive setup to create or update configuration file.

	This command walks you through creating a configuration file with
	interactive prompts. Use --migrate-env to read values from an existing
	.env file (useful for one-time migration).
	"""
	setup_config(config_path=config_path, migrate_env=migrate_env)


app.command()(poll)


@app.command()
def label(
	repo: Annotated[str, typer.Argument(help="owner/repo, or only repo if the owner is configured")],
	tag: str,
	owner: str | None = None,
	label: str | None = typer.Option(None, "--label", help="Label to add (default: [poll] release_label)"),
	config_path: Path | None = typer.Option(None, "--config-path", help="Path to config file"),
):
	"""Add the release label and a release comment to each PR of a release.

	PRs that have the label already are skipped.
	"""
	with exit_on_error(*CONFIG_ERRORS):
		loader = TomlConfigLoader(config_path)
		config = loader.load()
		repo_owner, repo_name = _get_owner_and_name(repo, owner, config.github.owner)
		label = label or load_poll_config(loader.config_path).get("release_label")
		if not label:
			raise ValueError("No label given. Use --label or add [poll] release_label to your config file.")

	github = GitHubClient(config.github.token)
	with exit_on_error(RequestException, context=f"{repo_owner}/{repo_name} {tag}"):
		repository = github.get_repository(repo_owner, repo_name)
		label_release(github, repository, tag, label)
	typer.echo(f"Labeled PRs of {repo_owner}/{repo_name} {tag}")


if __name__ == "__main__":
	app()
