# Upgrading to v3

Each section says what changes and what to do. The changes that affect the most users come first.

- [Command line](#command-line)
- [Library](#library)
- [Web API](#web-api)

## Command line

### The default prompt is no longer for Frappe

The default prompt now works for any project. The prompt of v2 is still included, as the `frappe` preset.

**If your project is ERPNext or another Frappe app**, add this line at the top of `config.toml`, before the first section:

```toml
prompt_preset = "frappe"
```

If you set `prompt_path`, nothing changes.

Cached summaries do not change with the prompt. Summaries from v2 stay as they are. If you already ran v3 with the wrong prompt, run `generate` once with `--no-db-read`. This writes the summaries again.

### Filters have defaults

In v2, a filter that was not in the config file did not exclude anything. Now it has a default:

| Setting in `[filters]` | Default |
| --- | --- |
| `exclude_change_types` | `chore`, `refactor`, `ci`, `style`, `test` |
| `exclude_change_labels` | `skip-release-notes` |
| `exclude_authors` | `Copilot` |

If your config file sets all three filters, nothing changes. `setup` and `config.toml.example` set them.

There is one exception: accounts that end with `[bot]` are never in the list of authors and reviewers, whatever you set. You can remove them from `exclude_authors`.

**To disable a filter**, set it to an empty list:

```toml
[filters]
exclude_change_types = []
```

### Environment variables win over the config file

If `GH_TOKEN` or `LLM_API_KEY` is set, it replaces the token or the API key from the config file. `GH_TOKEN` is often set for the GitHub CLI.

**To use the values from the file**, unset the variables:

```bash
env -u GH_TOKEN -u LLM_API_KEY pretty-release-notes generate frappe/erpnext v15.38.4
```

### Incomplete release notes are not published

In v2, if the LLM failed for a change, the original line stayed in the release notes, and `poll` and `generate --yes` published them. Now:

- `generate` shows the failed changes and asks if you want to publish anyway.
- `generate --yes` does not publish and exits with code 1.
- `poll` does not publish. The next cycle tries the release again.

`generate` also exits with code 1 if GitHub rejects the update.

**In scripts**, expect exit code 1. Run the command again to retry. Finished summaries come from the cache. **If you use `poll`**, look for "FAILED" in its output. The cron job writes it to `~/.pretty-release-notes/poll.log`.

### Only OpenAI and Anthropic are included

Most other providers, for example Gemini and Mistral, need the `all` extra.

**If you use another provider**, install the extra:

```bash
uv tool install "pretty-release-notes[all]"
```

### `force_use_commits` in the config file works

In v2, `generate` ignored `force_use_commits = true` in the config file.

**If you have this setting but want to use PRs**, remove it.

## Library

### Prompt

- The builder uses the new default prompt. For the prompt of v2, call `.with_prompt_preset("frappe")` or pass `prompt_preset="frappe"` to `ReleaseNotesConfig`.
- The builder no longer reads `prompt.txt` from the current directory. To use such a file, call `.with_prompt_file(Path("prompt.txt"))`.
- `ReleaseNotesConfig.prompt_path` is `None` if you did not set it. To read the prompt, call `ReleaseNotesConfig.get_prompt()`.

### Filters

The [defaults](#filters-have-defaults) also apply to `ReleaseNotesBuilder`, `FilterConfig` and the config loaders. To disable a filter, pass an empty set, for example `.with_filters(exclude_types=set())`.

### Environment variables

`TomlConfigLoader` also prefers `GH_TOKEN` and `LLM_API_KEY` over the file. The builder and `ReleaseNotesConfig` do not read the environment.

### Errors

- `generate_release_notes()` raises `IncompleteReleaseNotesError` if the summary of any change failed. To use the partial release notes as in v2, catch the error and read `error.notes`.
- If the release does not exist, `generate_release_notes()` raises `requests.HTTPError`. In v2, it was a `KeyError`.

### Providers

If you use a provider other than OpenAI and Anthropic, depend on `pretty-release-notes[all]`.

### Renamed and removed names

| v2 | v3 |
| --- | --- |
| Module `pretty_release_notes.openai_client` | `pretty_release_notes.llm`, with the same names |
| `CompositeProgressReporter` | Removed. Write a `ProgressReporter` that calls your other reporters |
| `ExecutionStrategy` and its subclasses, `execution_strategy` argument of `ReleaseNotesGenerator` | Removed. Remove the argument. The third positional argument is now `cache` |
| `database.get_db()` | `database.open_db()`, a context manager |
| `database.Database` | `SummaryCache`, a protocol. The argument `pr_no` of its methods is now `key` |
| `delete_sentence()` | Removed. To replace a cached summary, store a new one |

Use a `SQLiteDatabase` object only in the thread that created it.

`OpenAIConfig`, `with_openai()`, the `openai=` argument and the `[openai]` section continue to work.

### Deprecated config loaders

These classes continue to work, but emit a `DeprecationWarning`:

- `DictConfigLoader`: use `ReleaseNotesConfig` or `ReleaseNotesBuilder`.
- `EnvConfigLoader`: use `TomlConfigLoader`. If `GH_TOKEN` and `LLM_API_KEY` are set in the environment, it does not need a config file. It does not read a `.env` file. To convert one, run `pretty-release-notes setup --migrate-env`.

## Web API

The REST API server is removed, with the package `pretty_release_notes.web` and the `web` extra. It had no authentication and kept jobs and credentials in memory.

**Do one of these:**

- Call the library from your own app. See [Use in an App](../README.md#use-in-an-app).
- Stay on v2: `pip install "pretty-release-notes[web]<3"`.
