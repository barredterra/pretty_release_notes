import pytest


@pytest.fixture(autouse=True)
def no_credentials_in_environment(monkeypatch):
	"""The environment wins over config files, so the developer's own variables must not leak into tests."""
	monkeypatch.delenv("GH_TOKEN", raising=False)
	monkeypatch.delenv("LLM_API_KEY", raising=False)
