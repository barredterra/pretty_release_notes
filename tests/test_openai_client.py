"""Tests for the any-llm-backed chat client wrapper."""

import asyncio
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock, patch

import pytest
from any_llm import AnyLLM
from any_llm.exceptions import (
	AnyLLMError,
	MissingApiKeyError,
	ProviderError,
	RateLimitError,
	UnsupportedProviderError,
)

from pretty_release_notes.openai_client import format_model_name, get_chat_response


def _mock_completion_response(content: str | None):
	return SimpleNamespace(
		choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
	)


class TestOpenAIClient:
	"""Test the compatibility wrapper around any-llm."""

	@patch("any_llm.acompletion")
	def test_plain_model_defaults_to_openai_provider_for_backward_compatibility(self, mock_acompletion):
		mock_acompletion.return_value = _mock_completion_response("summary")

		result = get_chat_response(
			content="Write a summary",
			model="gpt-4.1",
			api_key="test-key",
		)

		assert result == "summary"
		mock_acompletion.assert_called_once_with(
			messages=[{"role": "user", "content": "Write a summary"}],
			model="gpt-4.1",
			provider="openai",
			api_key="test-key",
			client_args={"unified_exceptions": True, "timeout": 900.0},
			service_tier="auto",
		)

	@patch("any_llm.acompletion")
	def test_openai_flex_models_keep_service_tier(self, mock_acompletion):
		mock_acompletion.return_value = _mock_completion_response("summary")

		get_chat_response(
			content="Write a summary",
			model="gpt-5",
			api_key="test-key",
		)

		mock_acompletion.assert_called_once_with(
			messages=[{"role": "user", "content": "Write a summary"}],
			model="gpt-5",
			provider="openai",
			api_key="test-key",
			client_args={"unified_exceptions": True, "timeout": 900.0},
			service_tier="flex",
		)

	@patch("any_llm.acompletion")
	def test_reasoning_effort_is_passed_when_configured(self, mock_acompletion):
		mock_acompletion.return_value = _mock_completion_response("summary")

		get_chat_response(
			content="Write a summary",
			model="openai:gpt-5",
			api_key="test-key",
			reasoning_effort="high",
		)

		mock_acompletion.assert_called_once_with(
			messages=[{"role": "user", "content": "Write a summary"}],
			model="openai:gpt-5",
			api_key="test-key",
			client_args={"unified_exceptions": True, "timeout": 900.0},
			service_tier="flex",
			reasoning_effort="high",
		)

	@patch("any_llm.acompletion")
	def test_provider_prefixed_model_is_passed_through_to_any_llm(self, mock_acompletion):
		mock_acompletion.return_value = _mock_completion_response("summary")

		result = get_chat_response(
			content="Write a summary",
			model="anthropic:claude-sonnet-4-5",
			api_key="test-key",
		)

		assert result == "summary"
		mock_acompletion.assert_called_once_with(
			messages=[{"role": "user", "content": "Write a summary"}],
			model="anthropic:claude-sonnet-4-5",
			api_key="test-key",
			client_args={"unified_exceptions": True},
		)

	def test_format_model_name_supports_provider_prefixed_models(self):
		assert format_model_name("openai:gpt-4.1") == "OpenAI gpt-4.1"
		assert format_model_name("gpt-4.1") == "OpenAI gpt-4.1"
		assert format_model_name("openrouter:deepseek-r1") == "openrouter:deepseek-r1"

	@patch("any_llm.acompletion")
	def test_prefixed_openai_models_keep_openai_specific_kwargs(self, mock_acompletion):
		mock_acompletion.return_value = _mock_completion_response("summary")

		get_chat_response(
			content="Write a summary",
			model="openai:gpt-5",
			api_key="test-key",
		)

		mock_acompletion.assert_called_once_with(
			messages=[{"role": "user", "content": "Write a summary"}],
			model="openai:gpt-5",
			api_key="test-key",
			client_args={"unified_exceptions": True, "timeout": 900.0},
			service_tier="flex",
		)

	@patch("any_llm.acompletion")
	def test_worker_thread_drains_background_cleanup_tasks(self, mock_acompletion):
		state = {"cleanup_finished": False}

		async def fake_acompletion(**kwargs):
			async def background_cleanup():
				await asyncio.sleep(0)
				state["cleanup_finished"] = True

			asyncio.create_task(background_cleanup())
			return _mock_completion_response("summary")

		mock_acompletion.side_effect = fake_acompletion

		with ThreadPoolExecutor(max_workers=1) as executor:
			result = executor.submit(
				get_chat_response,
				content="Write a summary",
				model="gpt-5",
				api_key="test-key",
			).result()

		assert result == "summary"
		assert state["cleanup_finished"] is True


@pytest.fixture
def no_backoff(monkeypatch):
	monkeypatch.setattr(cast(Any, get_chat_response).retry, "wait", Mock(return_value=0))


@pytest.fixture
def llm_server(monkeypatch):
	"""A local LLM API that always returns `server.status` and `server.error`."""

	class Handler(BaseHTTPRequestHandler):
		def do_POST(self):
			server.request_count += 1
			self.rfile.read(int(self.headers["Content-Length"]))
			body = json.dumps({"error": server.error}).encode()
			self.send_response(server.status)
			self.send_header("Content-Type", "application/json")
			self.send_header("Content-Length", str(len(body)))
			# Turns off the retries inside the provider SDKs, which wait between attempts.
			self.send_header("x-should-retry", "false")
			self.end_headers()
			self.wfile.write(body)

		def log_message(self, format, *args):
			pass

	server = cast(Any, ThreadingHTTPServer(("127.0.0.1", 0), Handler))
	server.request_count = 0
	server.error = {"message": "server says no"}
	base_url = f"http://127.0.0.1:{server.server_port}"
	monkeypatch.setenv("OPENAI_BASE_URL", base_url)
	monkeypatch.setenv("ANTHROPIC_BASE_URL", base_url)

	thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
	thread.start()
	yield server
	server.shutdown()
	thread.join()
	server.server_close()


def _get_response(model: str = "openai:some-model", api_key: str = "test-key") -> str:
	response: str = get_chat_response(content="Write a summary", model=model, api_key=api_key)
	return response


@pytest.mark.usefixtures("no_backoff")
class TestRetries:
	@pytest.mark.parametrize("provider", ["openai", "anthropic"])
	@pytest.mark.parametrize(
		("status", "expected_requests"),
		[(400, 1), (401, 1), (403, 1), (404, 1), (408, 6), (409, 6), (429, 6), (500, 6), (529, 6)],
	)
	def test_only_temporary_http_errors_are_retried(self, llm_server, provider, status, expected_requests):
		llm_server.status = status

		with pytest.raises(AnyLLMError, match="server says no") as error:
			_get_response(f"{provider}:some-model")

		assert error.value.status_code == status
		assert llm_server.request_count == expected_requests

	def test_exhausted_quota_is_not_retried(self, llm_server):
		llm_server.status = 429
		llm_server.error = {"message": "You exceeded your current quota", "code": "insufficient_quota"}

		with pytest.raises(RateLimitError, match="exceeded your current quota"):
			_get_response()

		assert llm_server.request_count == 1

	@patch("any_llm.acompletion")
	def test_connection_error_is_retried(self, mock_acompletion):
		mock_acompletion.side_effect = [ProviderError("Connection error."), _mock_completion_response("summary")]

		assert _get_response() == "summary"
		assert mock_acompletion.call_count == 2
		assert _was_retried()

	@pytest.mark.parametrize("empty_content", [None, "", " \n"])
	@patch("any_llm.acompletion")
	def test_empty_response_is_retried(self, mock_acompletion, empty_content):
		mock_acompletion.side_effect = [_mock_completion_response(empty_content), _mock_completion_response("summary")]

		assert _get_response() == "summary"
		assert mock_acompletion.call_count == 2

	def test_missing_api_key_is_not_retried(self, monkeypatch):
		monkeypatch.delenv("OPENAI_API_KEY", raising=False)

		with pytest.raises(MissingApiKeyError):
			_get_response(api_key="")

		assert not _was_retried()

	def test_unknown_provider_is_not_retried(self):
		with pytest.raises(UnsupportedProviderError):
			_get_response("unknown:some-model")

		assert not _was_retried()

	def test_missing_provider_sdk_names_the_extra_to_install(self, monkeypatch):
		provider_class = AnyLLM.get_provider_class("anthropic")
		monkeypatch.setattr(provider_class, "MISSING_PACKAGES_ERROR", ImportError("No module named 'anthropic'"))

		with pytest.raises(ImportError, match=r"anthropic.*pretty-release-notes\[all\]"):
			_get_response("anthropic:some-model")

		assert not _was_retried()


def _was_retried() -> bool:
	"""The `no_backoff` fixture replaces the wait function, which tenacity calls before each retry."""
	wait: Mock = cast(Any, get_chat_response).retry.wait
	return wait.call_count > 0


@pytest.mark.parametrize(
	"code",
	[
		"import pretty_release_notes",
		"from typer.testing import CliRunner; from pretty_release_notes.main import app; "
		"assert CliRunner().invoke(app, ['--help']).exit_code == 0",
	],
	ids=["import", "help"],
)
def test_any_llm_is_not_imported_until_used(code):
	check = "import sys; assert 'any_llm' not in sys.modules"
	subprocess.run([sys.executable, "-c", f"{code}; {check}"], check=True)
