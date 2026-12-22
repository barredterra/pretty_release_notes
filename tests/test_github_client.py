from typing import cast
from unittest.mock import patch

import pytest
from requests import HTTPError, Response
from requests.adapters import HTTPAdapter

from pretty_release_notes.github_client import GitHubClient
from pretty_release_notes.models import Repository


def test_reads_retry_but_comment_and_label_writes_do_not():
	# After a 502 or 504, GitHub may already have applied a write. A retry could add a duplicate comment.
	client = GitHubClient("gh-token")

	read_adapter = cast(HTTPAdapter, client.session.get_adapter("https://api.github.com"))
	write_adapter = cast(HTTPAdapter, client.write_session.get_adapter("https://api.github.com"))

	assert read_adapter.max_retries.total == 3
	assert write_adapter.max_retries.total == 0
	assert client.write_session.headers["Authorization"] == "Bearer gh-token"


def test_get_release_raises_for_missing_tag():
	client = GitHubClient("gh-token")
	repository = Repository(
		owner="owner",
		name="repo",
		url="https://api.github.com/repos/owner/repo",
		html_url="https://github.com/owner/repo",
	)
	response = Response()
	response.status_code = 404
	response._content = b'{"message": "Not Found"}'

	with patch.object(client.session, "get", return_value=response), pytest.raises(HTTPError, match="404"):
		client.get_release(repository, "v9.9.9")
