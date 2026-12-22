Turn GitHub's auto-generated release notes into human-readable sentences.

Go from this:

![Original](https://raw.githubusercontent.com/barredterra/pretty_release_notes/main/img/original.png)

To this:

![Modified](https://raw.githubusercontent.com/barredterra/pretty_release_notes/main/img/modified.png)

## Features

- **AI-Powered Summaries** - Converts technical PR titles into clear, user-friendly sentences
- **Smart Filtering** - Automatically excludes non-user-facing changes (chore, ci, refactor, test, style). You can change or disable the [filters](#filters)
- **Revert Detection** - Automatically filters out PRs that were reverted within the same release
- **Backport Intelligence** - Reuses summaries from original PRs for backports, maintaining consistency
- **Author & Reviewer Attribution** - Credits human contributors while excluding bots
- **Intelligent Caching** - Stores generated summaries to avoid redundant API calls and reduce costs
- **Grouped Release Notes** - Optional grouping by conventional commit type (Features, Bug Fixes, Performance, etc.) or by area (Accounts, Stock, etc.)
- **Format Defined by Maintainers** - Each repository can contain its own prompt, filters and headings. See [Let the Repository Define the Format](#let-the-repository-define-the-format)
- **Multi-Mode Architecture** - Use as CLI tool or Python library
- **Rich Context** - Incorporates PR descriptions, linked issues, and code diffs for accurate summaries
- **Interactive Setup** - Guided configuration with validation and migration from legacy formats

> [!NOTE]
> The default prompt works for any project. For [ERPNext](https://github.com/frappe/erpnext) and other apps on the [Frappe Framework](https://github.com/frappe/frappe), use the `frappe` prompt preset. See [Prompt](#prompt).

## Installation

```bash
uv tool install pretty-release-notes
```

This puts the `pretty-release-notes` command on your PATH. To run it once without installing, use `uvx pretty-release-notes`. Without [uv](https://docs.astral.sh/uv/), `pip install pretty-release-notes` works as well.

This includes support for OpenAI and Anthropic models. Most other providers, for example Gemini and Mistral, need the `all` extra. It is much larger:

```bash
uv tool install "pretty-release-notes[all]"
```

If you used v2, read [Upgrading to v3](https://github.com/barredterra/pretty_release_notes/blob/main/docs/upgrading-to-v3.md) first.

## Configuration

### Interactive Setup (Recommended)

The easiest way to configure the tool is using the interactive setup command:

```bash
pretty-release-notes setup
```

This will:
- Guide you through all configuration options with helpful prompts
- Show sane defaults for each setting
- Create the config file at `~/.pretty-release-notes/config.toml`, or update it if it exists

An update keeps your comments and all settings that `setup` does not ask for. Press Enter to keep a value. Type a space to clear it. A legacy `[openai]` section is moved to `[llm]`, without the comment lines in it.

**First-time migration from .env?** Use the `--migrate-env` flag:
```bash
pretty-release-notes setup --migrate-env
```
This will read your existing `.env` file and suggest those values as defaults.

### Manual Setup

Alternatively, copy `config.toml.example` to `~/.pretty-release-notes/config.toml` and fill in your credentials:

```bash
# Create config directory
mkdir -p ~/.pretty-release-notes

# Download the example config
curl -o ~/.pretty-release-notes/config.toml https://raw.githubusercontent.com/barredterra/pretty_release_notes/main/config.toml.example

# Edit with your credentials
nano ~/.pretty-release-notes/config.toml
```

### Configuration Format

The configuration file uses TOML format with sections for GitHub credentials, LLM settings, database caching, and filters. The canonical section name is `[llm]`, while the legacy `[openai]` section is still accepted for backward compatibility. Prefer fully qualified `provider:model` values such as `openai:gpt-4.1`; unqualified model names are still accepted and default to OpenAI for backward compatibility. You can also set `reasoning_effort` to `none`, `low`, `medium`, `high`, or `xhigh` for supported models/providers. See [`config.toml.example`](https://github.com/barredterra/pretty_release_notes/blob/main/config.toml.example) for the complete structure and all available options.

You can override the config location using the `--config-path` flag.

### Environment Variables

`GH_TOKEN` and `LLM_API_KEY` win over the tokens in the config file. If both are set, you do not need a config file. A file that you select with `--config-path` must exist.

### Filters

These changes and authors are excluded by default:

| Setting in `[filters]` | Default |
| --- | --- |
| `exclude_change_types` | `chore`, `refactor`, `ci`, `style`, `test` |
| `exclude_change_labels` | `skip-release-notes` |
| `exclude_authors` | `Copilot` |

A setting in `config.toml` replaces its default. An empty list disables the filter, for example `exclude_change_types = []`.

`exclude_authors` removes names from the list of authors and reviewers, but keeps their changes. Names that end with `[bot]`, such as `dependabot[bot]`, are always removed. So you only need to add bots that use a normal account.

### Prompt

The prompt tells the LLM how to write the sentences. Two [prompts](https://github.com/barredterra/pretty_release_notes/tree/main/pretty_release_notes/prompts) are included:

- `default`: for any project.
- `frappe`: for ERPNext and other Frappe apps. It knows about DocTypes, fields and reports.

Select one in `config.toml`, or for a single run with `--prompt-preset frappe`:

```toml
prompt_preset = "frappe"
```

To use your own prompt, set `prompt_path` in `config.toml` or use `--prompt-path`. A prompt path wins over a preset, but `--prompt-preset` wins over a `prompt_path` in `config.toml`.

Cached summaries do not change when you change the prompt. Use `--no-db-read` to write them again. To try a prompt first, see [Tune a Prompt](#tune-a-prompt).

### AI Note

The release notes end with a collapsed "AI content" section. It names the model, links to this tool and lists the excluded labels and types. To change the text, set `ai_note` in `config.toml`. `{model}` is the name of the model:

```toml
ai_note = "Written by {model} and checked by our team."
```

An empty text removes the section. In the library, use `.with_ai_note("...")`.

### Let the Repository Define the Format

Maintainers can define the format of the release notes in their own repository. Create `.github/pretty-release-notes.toml` on the default branch, for example:

```toml
prompt = '''
You write release notes for the users of a web shop.
Summarize this change in one sentence. Do not mention code.
'''
force_use_commits = false
ai_note = "Written by {model} and checked by our team."

[filters]
exclude_change_types = ["chore", "ci", "refactor", "test"]
exclude_change_labels = ["skip-release-notes"]
exclude_authors = ["Copilot", "my-ci-account"]

[grouping]
group_by_area = true
area_headings = { cart = "Shopping Cart", checkout = "Checkout", payment = "Checkout" }
general_heading = "General"
breaking_changes_heading = "Breaking Changes"
type_headings = { feat = "New", fix = "Fixed" }
other_heading = "Other Changes"
```

All settings are optional. To use a built-in [prompt](#prompt), set `prompt_preset = "frappe"` instead of `prompt`. The names are the same as in `config.toml`, except `area_headings`. It sets the [areas](#grouping-by-area) of this repository, so it does not need the repository name.

`generate`, `preview`, `poll`, the GitHub Action and the library use this file. The first of these that has a setting wins:

1. The command line
2. The file in the repository
3. The `config.toml` or the library configuration of the person who runs the tool
4. The defaults

The person who runs the tool controls everything else, such as the model, the API keys and the cache. If the file contains other settings, is not valid, is larger than 20 KB or cannot be read, the command stops and does not publish anything.

The tool always reads the file from the default branch, also for old releases. So you can change the format and then generate the notes of an old release again. [Cached summaries](#prompt) do not change with the prompt.

`preview` shows the result for one PR. To try a prompt before you merge it to the default branch, use [`preview --prompt-path`](#tune-a-prompt).

## Usage

### GitHub Action

The action rewrites the release notes when you publish a release. Add the API key of your LLM provider as a [secret](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets) and create `.github/workflows/release-notes.yml`:

```yaml
name: Release Notes

on:
  release:
    types: [published]

permissions:
  contents: write # update the release
  pull-requests: read
  issues: read

jobs:
  release-notes:
    runs-on: ubuntu-latest
    steps:
      - uses: barredterra/pretty_release_notes@v3.0.0
        with:
          llm-api-key: ${{ secrets.LLM_API_KEY }}
```

The action runs on Linux and macOS runners. Use an exact version, because there is no `v3` tag.

| Input | Description |
| --- | --- |
| `llm-api-key` | API key of the LLM provider. Required |
| `github-token` | Default: the token of the workflow. For a release in another repository, use a token with access to that repository |
| `repository` | `owner/repo` that contains the release. Default: the repository of the workflow |
| `tag` | Tag of the release. Default: the release that started the workflow |
| `previous-tag` | Tag to compare with. Default: GitHub selects it |
| `model` | For example `openai:gpt-4.1` |
| `all-providers` | Set to `true` to use an LLM provider other than OpenAI and Anthropic. The installation then takes longer |

To set the prompt, the filters and the headings, add a [`.github/pretty-release-notes.toml`](#let-the-repository-define-the-format) file to the repository that contains the release. You do not need to check out the repository.

If a summary fails or GitHub rejects the update, the step fails. Run the job again to retry.

There is no cache between runs. Each run writes all summaries again, and a [backport](#backports) gets its own summary.

#### Releases Created by a Workflow

A release that a workflow creates with the default `GITHUB_TOKEN` does not start other workflows. In this case, run the action in the same job, after the step that creates the release, and set `tag`. This example uses `semantic-release`:

```yaml
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - run: npx --yes semantic-release
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}

      # The tag is empty if there is no new release
      - id: release
        run: echo "tag=$(git tag --points-at HEAD)" >> "$GITHUB_OUTPUT"

      - if: steps.release.outputs.tag
        uses: barredterra/pretty_release_notes@v3.0.0
        with:
          llm-api-key: ${{ secrets.LLM_API_KEY }}
          tag: ${{ steps.release.outputs.tag }}
```

The job needs the permissions of both steps. If a pushed tag starts your workflow, use `tag: ${{ github.ref_name }}`.

### CLI

After installation, you can use the CLI in several ways:

```bash
# View all commands
pretty-release-notes --help

# Generate release notes
pretty-release-notes generate erpnext v15.38.4  # using owner from config.toml
pretty-release-notes generate alyf-de/banking v0.0.1
pretty-release-notes generate --owner alyf-de banking v0.0.1  # same as above

# Use a custom config file
pretty-release-notes generate --config-path /path/to/config.toml erpnext v15.38.4

# Specify custom comparison range
pretty-release-notes generate erpnext v15.38.4 --previous-tag v15.38.0

# Use the prompt for ERPNext and Frappe apps
pretty-release-notes generate erpnext v15.38.4 --prompt-preset frappe

# Override reasoning effort for a single run
pretty-release-notes generate erpnext v15.38.4 --reasoning-effort high

# Override the model for a single run
pretty-release-notes generate erpnext v15.38.4 --model anthropic:claude-sonnet-4-5

# Override settings from config.toml for a single run
pretty-release-notes generate erpnext v15.38.4 --no-group-by-type --force-use-commits
```

Example output:

```markdown
---- Original ----
## What's Changed
* fix: list view and form status not same for purchase order (backport #43690) (backport #43692) by @mergify in https://github.com/frappe/erpnext/pull/43706


**Full Changelog**: https://github.com/frappe/erpnext/compare/v15.38.3...v15.38.4

---- Modified ----
## What's Changed
* Removes unnecessary decimal precision checks for _per_received_ and _per_billed_ fields in **Purchase Order**, so the list view status and form status remain consistent. https://github.com/frappe/erpnext/pull/43706


**Full Changelog**: https://github.com/frappe/erpnext/compare/v15.38.3...v15.38.4
**Authors**: @rohitwaghchaure
```

If the LLM fails for a change or returns an empty response, the release notes are incomplete. `generate` then shows the partial notes and the failed changes, and asks if you want to publish anyway. With `--yes`, it does not publish and exits with code 1. If you run the command again, finished summaries come from the cache. `generate` also exits with code 1 if GitHub rejects the update.

#### Tune a Prompt

`preview` prints the summary of one PR, so you can try a prompt or a model without a whole release:

```bash
pretty-release-notes preview frappe/erpnext 43706 --prompt-path my_prompt.txt
pretty-release-notes preview frappe/erpnext 43706 --prompt-preset frappe --model anthropic:claude-sonnet-4-5
```

It asks the LLM each time. It does not read or write the cache, and it does not change anything on GitHub. The [filters](#filters) do not apply. Only the summary goes to stdout, so you can compare the results of two prompts with `diff`.

#### Scripts and CI

In scripts, set the secrets as [environment variables](#environment-variables) and use `--yes` or `--output`, so that `generate` does not ask:

```bash
export GH_TOKEN=... LLM_API_KEY=...

# Publish the release notes on GitHub
pretty-release-notes generate frappe/erpnext v15.38.4 --yes --no-database

# Write the release notes to a file. Do not publish them
pretty-release-notes generate frappe/erpnext v15.38.4 --output notes.md
```

Use both options to publish the release notes and write them to a file. If a summary failed, the file contains the partial notes, nothing is published, and the exit code is 1.

If the configuration is not valid or a GitHub request fails, the command prints one line to stderr and exits with code 1.

### Library Usage

You can also use `pretty_release_notes` as a Python library in your own projects:

```python
from pretty_release_notes import ReleaseNotesBuilder

# Build a client with configuration
client = (
    ReleaseNotesBuilder()
    .with_github_token("ghp_your_token")
    .with_llm(
        "sk_your_key",
        model="openai:gpt-4.1",  # or model="anthropic:claude-sonnet-4-5"
        reasoning_effort="medium",
    )
    .with_database("sqlite")
    .with_filters(
        exclude_types={"chore", "ci", "refactor"},
        exclude_labels={"skip-release-notes"},
    )  # Optional: a filter that is not set keeps its default, an empty set disables it
    .with_prompt_preset("frappe")  # Optional: the default prompt works for any project
    .build()
)

# Generate release notes
notes = client.generate_release_notes(
    owner="frappe",
    repo="erpnext",
    tag="v15.38.4",
    previous_tag_name="v15.38.0",  # Optional: custom comparison range
)
print(notes)

# Optionally update on GitHub
updated = client.update_github_release("frappe", "erpnext", "v15.38.4", notes)
if not updated:
    print("GitHub rejected the update")
```

If the summary of any change fails, `generate_release_notes` raises `IncompleteReleaseNotesError`. The other summaries are finished and cached first, so a retry is cheap. The error contains the partial notes and one description for each failed change:

```python
from pretty_release_notes import IncompleteReleaseNotesError

try:
    notes = client.generate_release_notes("frappe", "erpnext", "v15.38.4")
except IncompleteReleaseNotesError as e:
    print(e.failed)
    notes = e.notes  # only if you accept incomplete notes
```

Use `.with_prompt("...")` to pass your own prompt as text, for example from a database, or `.with_prompt_file(path)` to read it from a file. Text wins over a file, and a file wins over a preset.

If the repository [defines the format](#let-the-repository-define-the-format), its settings win over those of the builder. If its file is not valid, `generate_release_notes` raises `RepositoryConfigError`, a `ValueError`.

For more examples, see [`examples/library_usage.py`](https://github.com/barredterra/pretty_release_notes/blob/main/examples/library_usage.py).

#### Use in an App

By default, summaries are cached in a SQLite file in the home directory. Everything that runs as the same OS user shares this file. On a server with several tenants, give each tenant its own cache.

To store the summaries in the database of your app, pass an object with these two methods:

```python
from pretty_release_notes import ReleaseNotesBuilder, Repository


class AppCache:
    def get_sentence(self, repository: Repository, key: str) -> str | None:
        """Return the stored summary, or None."""
        return db.get_value("summaries", owner=repository.owner, repo=repository.name, key=key)

    def store_sentence(self, repository: Repository, key: str, sentence: str) -> None:
        """Store a new summary, or replace the old one."""
        db.set_value("summaries", sentence, owner=repository.owner, repo=repository.name, key=key)
        db.commit()


client = (
    ReleaseNotesBuilder()
    .with_github_token("ghp_your_token")
    .with_llm("sk_your_key")
    .with_cache(AppCache())
    .with_progress_reporter(reporter)  # Optional: a subclass of `ProgressReporter`
    .build()
)
```

- `db` is a placeholder for the database API of your app. `key` is a PR number or a commit SHA.
- The cache and the progress reporter are called in the thread that calls `generate_release_notes`, while the work is in progress. They can use database connections and other thread-local state. Only GitHub and LLM requests run in other threads.
- `store_sentence` is called as soon as a summary is ready. Commit there. Then finished summaries are kept if another change fails or the run is interrupted.
- If the cache or the progress reporter raises an exception, the run stops. LLM requests that have not started are cancelled. The run waits for those that have started.
- `no_read` and `no_write` of `with_database` also apply to your cache.

### Automated Polling

Run release note generation automatically whenever a new release is published. Add the repos you want to watch to your config:

```toml
[poll]
repos = ["frappe/erpnext", "frappe/frappe"]
```

Then set it up:

```bash
# Seed state with current releases (so existing ones aren't reprocessed)
pretty-release-notes poll --seed

# Install a cron job that polls every 15 minutes
pretty-release-notes poll --install-cron
```

You can also run a single poll cycle manually:

```bash
pretty-release-notes poll
```

The poll command uses the same config, database, and filters as `generate`. Each repository can [define its own format](#let-the-repository-define-the-format). It always needs a config file for the `[poll]` section. Cron does not know the environment variables of your shell, so put the tokens into the config file too. Processed releases are tracked in `~/.pretty-release-notes/processed_releases.json`.

If the summary of any change fails or the config file in the repository is not valid, `poll` does not publish the release notes. The next cycle tries the release again. Finished summaries come from the cache.

Some repositories publish releases that are not versions, for example rolling releases for build artifacts. GitHub generates notes for them from an unrelated previous tag, so they can contain many PRs that are not in a release. To skip them, set glob patterns for their tags:

```toml
[poll]
repos = ["frappe/erpnext", "frappe/frappe"]
exclude_tags = ["assets-*"]
```

`poll` does not change the release notes of excluded releases and does not label their PRs. The `label` command does not use `exclude_tags`.

#### Release Label and Comment

`poll` can also add a label and a comment to each PR of a release, like `semantic-release` does. Use this when `semantic-release` fails to do it for large releases. Set the label in your config:

```toml
[poll]
repos = ["frappe/erpnext"]
release_label = "released"
```

If `release_label` is not set, `poll` does not change PRs.

In each cycle, `poll` adds the label and this comment to each PR of a new release:

```markdown
:tada: This PR is included in version 16.54.0 :tada:

The release is available on [GitHub release](https://github.com/frappe/erpnext/releases/tag/v16.54.0)
```

- The PRs come from the release notes that GitHub generates. This includes PRs that the filters remove from the release notes. The original PRs of backports do not change.
- PRs that have the label already do not change.
- `poll` sends one write per second. If GitHub returns an error or a rate limit, `poll` stops labeling for this cycle and continues with the remaining PRs in the next cycle. The release notes step continues.
- Labeled releases are tracked separately from processed releases. A failure in one step does not repeat the other step.
- `poll --seed` also marks the current releases as labeled. If you set `release_label` after you seeded, run `poll --seed` again. Otherwise the next cycle adds comments to the PRs of recent releases.
- A state file from an older version marks its processed releases as labeled too. Thus, only new releases get labels and comments.
- The token needs "Issues: Read and write" and "Pull requests: Read and write" permissions. The comments show the token's user as the author.

To label the PRs of one release manually:

```bash
pretty-release-notes label frappe/erpnext v16.54.0 --label released
```

## Authors and Reviewers

The authors and reviewers of the PRs are added to the release notes.

- An author who reviewed or merged their own PR or backport is not a reviewer.
- A non-author who reviewed or merged someone else's PR is a reviewer.
- The author of the original PR is also the author of the backport.

## Grouping by Area

Large releases are easier to read when each reader can go to the part of the product they use. Use `--group-by-area` or set `group_by_area = true` in `[grouping]`. This option takes precedence over `group_by_type`.

Each change goes to exactly one area:

1. If the conventional scope matches an area, use that area. For example, `fix(stock): ...` goes to "Stock".
2. If there is no matching scope and the PR labels match exactly one area, use that area.
3. Else, put the change in the "General" section. This includes changes that affect several areas.

Breaking changes come first, then "General", then the areas in the configured order. In each area, changes are grouped by type, and each group has a label, for example "Bug Fixes":

- If an area has more than 3 changes, each group is collapsed in a `<details>` block. The block summary shows the type and the count, for example "Features (2)".
- Else, each type label is a paragraph above its bullet list.

Scopes and labels mean different things in different repositories, so each repository has its own areas. Only `frappe/erpnext` has default areas. A repository without areas puts all changes in "General".

Maintainers can set the areas in [their repository](#let-the-repository-define-the-format), with `area_headings`. To set the areas of a repository in your `config.toml`, add a `[grouping.repo_area_headings."owner/repo"]` table. Keys are scopes or labels, values are headings. Several keys can share one heading. A table for `frappe/erpnext` replaces its default areas:

```toml
[grouping]
group_by_area = true
general_heading = "General"

[grouping.repo_area_headings."frappe/hrms"]
payroll = "Payroll"
"salary-slip" = "Payroll"
attendance = "Attendance"
```

## Backports

We try to use the same message for backports as for the original PR. For this, we look for `(backport #<number>)` _at the end_ of the PR title and check if we have existing messages for that PR in our database. If we do, we use the message for the original PR. If we don't, we create a new message for the backport.

This means that backports of backports are currently not supported / will get a new message. To get the same message, PRs must be a direct backport of the original PR.

## Development

```bash
git clone https://github.com/barredterra/pretty_release_notes
cd pretty_release_notes

python -m venv env
source env/bin/activate
pip install -e .[dev]
```

See [CONTRIBUTING.md](https://github.com/barredterra/pretty_release_notes/blob/main/CONTRIBUTING.md) for development setup, testing, code quality tools, and commit conventions.
