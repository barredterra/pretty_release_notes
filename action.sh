#!/usr/bin/env bash
# Last step of the GitHub Action. action.yml installs the CLI and sets the environment variables.
set -euo pipefail

if [ -z "$TAG" ]; then
	echo "::error::No release tag. Set the input 'tag', or start the workflow with the 'release' event."
	exit 1
fi
if [ -z "$LLM_API_KEY" ]; then
	echo "::error::The input 'llm-api-key' is empty. Make sure that the secret exists."
	exit 1
fi

options=(--yes --no-database)
if [ -n "$PREVIOUS_TAG" ]; then options+=(--previous-tag "$PREVIOUS_TAG"); fi
if [ -n "$MODEL" ]; then options+=(--model "$MODEL"); fi
if [ -n "$PROMPT_PRESET" ]; then options+=(--prompt-preset "$PROMPT_PRESET"); fi
if [ -n "$CONFIG_PATH" ]; then options+=(--config-path "$CONFIG_PATH"); fi

"$RUNNER_TEMP/pretty-release-notes/bin/pretty-release-notes" generate "${options[@]}" -- "$REPOSITORY" "$TAG"
