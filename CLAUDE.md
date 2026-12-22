# Pretty Release Notes

Rewrites the release notes that GitHub generates into readable sentences, with an LLM. It is a CLI, a Python library and a GitHub Action. `README.md` describes the features and all options.

## Commands

```bash
uv sync --extra dev        # or: pip install -e .[dev]

pytest                     # all tests, with coverage
pytest --no-cov tests/test_llm.py

ruff check --fix .
ruff format .
mypy .
pre-commit run --all-files # the lint checks of CI
```

Set `HOME` to a temporary directory when you run the real CLI. Otherwise, it uses the config, the cache and the poll state in `~/.pretty-release-notes/`.

## Where Things Are

- `generator.py` contains the workflow. It does not know the CLI: it reports `ProgressEvent`s, and `adapters/cli_progress.py` prints them.
- `api.py` is the library API. `main.py` is the CLI, except for `poll` (`poll.py`) and the prompts of `setup` (`setup_command.py`).
- `llm.py` is the only module that talks to an LLM, and `github_client.py` the only one that talks to GitHub.
- `docs/adr/` contains old decisions. Parts of them are out of date.

## Constraints

### Dependencies

- The package must be installable next to Frappe, because Frappe apps use the library and all apps of a bench share one environment. Frappe pins `requests` and `tenacity`, and the pins differ between its versions. Do not narrow our ranges for them. CI also runs the tests with the lowest allowed versions.
- Only the OpenAI and Anthropic SDKs are installed by default. The other providers are in the `all` extra, because they are large and one of them does not allow the `tenacity` version of newer Frappe versions.
- Import `any_llm` inside functions, never at the top of a module. The import is slow and would delay each command, even `--help`. A test checks this.
- `pyproject.toml` lists each package and the prompt files. Add new subpackages there, or they are missing in the wheel.

### Threads

- Only GitHub and LLM requests run in worker threads. Call the cache and the progress reporter only in the thread of the caller. Apps use thread-local state there, such as the database connection of a request. `SQLiteDatabase` also works only in the thread that created it.

### CI

- CI runs mypy through pre-commit, in an environment without the dependencies of the project, except for `types-requests`. There, the types from all other packages are `Any`. The code must pass both this check and a local `mypy .`.
- `action.yml` must work from a checkout without git tags: GitHub downloads actions without git metadata, but the package version comes from tags. So the action sets a fake version for `setuptools-scm`.
- The action installs from `uv.lock`. Update the lock file when you change dependencies.
- The action has no inputs for the format. Users set it in the repository file.
- The action passes inputs as environment variables to `action.sh`. Never insert `${{ inputs... }}` into a script.

### Compatibility

- Installed crontabs call `pretty-release-notes poll`, with or without `--config-path`. Keep this command line.
- Keep the old names `OpenAIConfig`, `with_openai()`, `openai=` and the `[openai]` section. A model without a provider means OpenAI.
- `DictConfigLoader` and `EnvConfigLoader` are deprecated. Do not use them in new code.
- A new option belongs in `ReleaseNotesConfig`, `TomlConfigLoader`, `ReleaseNotesBuilder` and `config.toml.example`. If it changes only the format of the release notes, also allow it in `core/repository_config.py`.

### Security

- Never print the GitHub token or the LLM API key. For this reason, tracebacks of the CLI do not show local variables, `setup` does not show current secrets or comments, and the config rejects tokens with line breaks.
- The file `.github/pretty-release-notes.toml` in the target repository is untrusted input. Never allow a setting there that reads local files, or changes the credentials, the model, the cache or a URL. Reject unknown settings and wrong types. Stop on each error, except if the file does not exist.

## Decisions

- **No incomplete release notes without consent.** If any summary fails, `generate()` finishes and caches the others, then raises `IncompleteReleaseNotesError` with the partial notes. `poll` leaves the release unprocessed and retries it in the next cycle.
- **Only temporary LLM errors are retried.** A wrong API key or an exhausted quota fails at once. Empty responses are retried, because one of them makes the release notes incomplete.
- **The cache key is the PR number or the commit SHA.** A direct backport uses the number of the original PR, so both get the same summary. The prompt and the model are not part of the key. The latest entry wins.
- **Maintainers define the format.** Their repository file wins over the config of the person who runs the tool. The generator merges it into a copy of the config, because `poll` and the library use one config for many repositories.
- **Precedence:** command line, then the repository file (format only), then `GH_TOKEN` and `LLM_API_KEY`, then the config file, then defaults. A flag overrides the file only if it is given, so flags like `--group-by-type` default to `None`.
- **Filters have defaults.** `None` keeps the default, and an empty set disables the filter. Accounts that end with `[bot]` are never credited, also with an empty set.
- **Area headings are per repository**, because scopes and labels mean different things in each repository. Only `frappe/erpnext` has defaults.
- **`setup` updates the config file in place** with `tomlkit`. It keeps comments and settings that it does not ask for.
- **`poll` tracks processed and labeled releases separately**, so a failure in one step does not repeat the other.
- **There is no web server.** A hosted service must be a separate app on top of the library.

## Conventions

- Python code uses tabs and 120 columns. Python 3.11 is the minimum.
- Replace GitHub and the LLM with fakes in tests, and test through the generator, the client or the CLI. `tests/test_failed_summaries.py` has both fakes. Tests never send real requests.
- Use Conventional Commits. `semantic-release` derives the version and the GitHub release from them. It does not update `CHANGELOG.md`.
- A breaking change needs a `BREAKING CHANGE:` footer that says what users must do. Also add it to the upgrade guide in `docs/`.
- Write docs in short, plain sentences.
