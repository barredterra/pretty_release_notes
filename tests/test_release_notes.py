from pretty_release_notes.core.config import GroupingConfig
from pretty_release_notes.generator import get_previous_tag_name
from pretty_release_notes.github_client import GitHubClient
from pretty_release_notes.models.pull_request import PullRequest
from pretty_release_notes.models.release_notes import ReleaseNotes, ReleaseNotesLine
from pretty_release_notes.models.repository import Repository


def test_revert_filtering_in_same_release():
	"""Test that reverted PRs and their reverts are filtered from the same release."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="frappe",
		name="frappe",
		url="https://api.github.com/repos/frappe/frappe",
		html_url="https://github.com/frappe/frappe",
	)

	# Create a PR that will be reverted
	original_pr = PullRequest(
		github=github,
		repository=repo,
		id=100,
		title="feat: add new feature",
		body="Implements feature X",
		html_url="https://example.com/100",
	)

	# Create the revert PR
	revert_pr = PullRequest(
		github=github,
		repository=repo,
		id=105,
		title='Revert "feat: add new feature"',
		body="Reverts frappe/frappe#100\n\nThis broke production",
		html_url="https://example.com/105",
	)

	# Create another unrelated PR
	other_pr = PullRequest(
		github=github,
		repository=repo,
		id=102,
		title="fix: unrelated bug fix",
		body="Fixes issue Y",
		html_url="https://example.com/102",
	)

	# Build release notes with all three PRs
	lines = [
		ReleaseNotesLine(original_line="", change=original_pr, sentence="Added new feature X"),
		ReleaseNotesLine(original_line="", change=other_pr, sentence="Fixed issue Y"),
		ReleaseNotesLine(original_line="", change=revert_pr, sentence="Reverted feature X"),
	]

	release_notes = ReleaseNotes(lines=lines)

	# Serialize without any filters
	output = release_notes.serialize()

	# Both the original and revert should be excluded
	assert "Added new feature X" not in output
	assert "Reverted feature X" not in output
	# The unrelated PR should still be included
	assert "Fixed issue Y" in output


def test_revert_without_original_in_release():
	"""Test that a revert PR appears if the original is not in the same release."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="frappe",
		name="frappe",
		url="https://api.github.com/repos/frappe/frappe",
		html_url="https://github.com/frappe/frappe",
	)

	# Create a revert PR for a PR not in this release
	revert_pr = PullRequest(
		github=github,
		repository=repo,
		id=200,
		title='Revert "feat: old feature"',
		body="Reverts frappe/frappe#50\n\nReverting old feature",
		html_url="https://example.com/200",
	)

	lines = [
		ReleaseNotesLine(original_line="", change=revert_pr, sentence="Reverted old feature"),
	]

	release_notes = ReleaseNotes(lines=lines)
	output = release_notes.serialize()

	# The revert should appear since the original PR #50 is not in this release
	assert "Reverted old feature" in output


def test_revert_filtering_with_excluded_original():
	"""Test that revert PRs are filtered even if the original PR is excluded by type."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="frappe",
		name="frappe",
		url="https://api.github.com/repos/frappe/frappe",
		html_url="https://github.com/frappe/frappe",
	)

	# Create a PR that will be filtered out by type
	original_pr = PullRequest(
		github=github,
		repository=repo,
		id=100,
		title="chore: update dependencies",
		body="Updates dependencies",
		html_url="https://example.com/100",
	)

	# Create the revert PR
	revert_pr = PullRequest(
		github=github,
		repository=repo,
		id=105,
		title='Revert "chore: update dependencies"',
		body="Reverts frappe/frappe#100\n\nThis broke something",
		html_url="https://example.com/105",
	)

	# Create another unrelated PR
	other_pr = PullRequest(
		github=github,
		repository=repo,
		id=102,
		title="fix: unrelated bug fix",
		body="Fixes issue Y",
		html_url="https://example.com/102",
	)

	# Build release notes with all three PRs
	lines = [
		ReleaseNotesLine(original_line="", change=original_pr, sentence="Updated dependencies"),
		ReleaseNotesLine(original_line="", change=other_pr, sentence="Fixed issue Y"),
		ReleaseNotesLine(original_line="", change=revert_pr, sentence="Reverted dependency update"),
	]

	release_notes = ReleaseNotes(lines=lines)

	# Serialize with type filter (exclude "chore")
	output = release_notes.serialize(exclude_change_types={"chore"})

	# The original chore PR should be filtered by type
	assert "Updated dependencies" not in output
	# The revert should ALSO be excluded because it reverts a PR in this release
	assert "Reverted dependency update" not in output
	# The unrelated PR should still be included
	assert "Fixed issue Y" in output


def test_group_by_type_with_multiple_types():
	"""Test grouping release notes by conventional commit type."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="test_org",
		name="test_repo",
		url="https://api.github.com/repos/test_org/test_repo",
		html_url="https://github.com/test_org/test_repo",
	)

	# Create PRs with different types
	feat_pr1 = PullRequest(
		github=github,
		repository=repo,
		id=1,
		title="feat: add new dashboard",
		body="",
		html_url="https://github.com/org/repo/pull/1",
	)

	feat_pr2 = PullRequest(
		github=github,
		repository=repo,
		id=2,
		title="feat(ui): improve navigation",
		body="",
		html_url="https://github.com/org/repo/pull/2",
	)

	fix_pr = PullRequest(
		github=github,
		repository=repo,
		id=3,
		title="fix: resolve login bug",
		body="",
		html_url="https://github.com/org/repo/pull/3",
	)

	no_type_pr = PullRequest(
		github=github,
		repository=repo,
		id=4,
		title="Update dependencies",
		body="",
		html_url="https://github.com/org/repo/pull/4",
	)

	# Create release notes
	lines = [
		ReleaseNotesLine(original_line="", change=feat_pr1, sentence="Added new dashboard"),
		ReleaseNotesLine(original_line="", change=feat_pr2, sentence="Improved navigation"),
		ReleaseNotesLine(original_line="", change=fix_pr, sentence="Fixed login bug"),
		ReleaseNotesLine(original_line="", change=no_type_pr, sentence="Updated dependencies"),
	]

	release_notes = ReleaseNotes(lines=lines)

	# Test with grouping enabled
	grouping = GroupingConfig(group_by_type=True)
	output = release_notes.serialize(grouping=grouping)

	# Verify sections are created
	assert "## Features" in output
	assert "## Bug Fixes" in output
	assert "## Other Changes" in output

	# Verify items are in correct sections
	lines_output = output.split("\n")
	feat_section_start = lines_output.index("## Features")
	fix_section_start = lines_output.index("## Bug Fixes")
	other_section_start = lines_output.index("## Other Changes")

	# Features should come before fixes
	assert feat_section_start < fix_section_start

	# Both feature PRs should be in Features section
	features_text = "\n".join(lines_output[feat_section_start:fix_section_start])
	assert "Added new dashboard" in features_text
	assert "Improved navigation" in features_text

	# Fix should be in Bug Fixes section
	fixes_text = "\n".join(lines_output[fix_section_start:other_section_start])
	assert "Fixed login bug" in fixes_text

	# No-type PR should be in Other Changes
	other_text = "\n".join(lines_output[other_section_start:])
	assert "Updated dependencies" in other_text


def test_group_by_type_with_filtering():
	"""Test that filtering works with grouping."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="test_org",
		name="test_repo",
		url="https://api.github.com/repos/test_org/test_repo",
		html_url="https://github.com/test_org/test_repo",
	)

	feat_pr = PullRequest(
		github=github,
		repository=repo,
		id=1,
		title="feat: add feature",
		body="",
		html_url="https://github.com/org/repo/pull/1",
	)

	chore_pr = PullRequest(
		github=github,
		repository=repo,
		id=2,
		title="chore: update deps",
		body="",
		html_url="https://github.com/org/repo/pull/2",
	)

	lines = [
		ReleaseNotesLine(original_line="", change=feat_pr, sentence="Added feature"),
		ReleaseNotesLine(original_line="", change=chore_pr, sentence="Updated deps"),
	]

	release_notes = ReleaseNotes(lines=lines)

	# Test with grouping and filtering
	grouping = GroupingConfig(group_by_type=True)
	output = release_notes.serialize(exclude_change_types={"chore"}, grouping=grouping)

	# Feature should be included
	assert "## Features" in output
	assert "Added feature" in output

	# Chore should be filtered out
	assert "Updated deps" not in output
	# No "Chores" section should exist
	assert "## Chores" not in output


def test_group_by_type_disabled():
	"""Test that grouping can be disabled (default behavior)."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="test_org",
		name="test_repo",
		url="https://api.github.com/repos/test_org/test_repo",
		html_url="https://github.com/test_org/test_repo",
	)

	pr1 = PullRequest(
		github=github,
		repository=repo,
		id=1,
		title="feat: add feature",
		body="",
		html_url="https://github.com/org/repo/pull/1",
	)

	pr2 = PullRequest(
		github=github,
		repository=repo,
		id=2,
		title="fix: fix bug",
		body="",
		html_url="https://github.com/org/repo/pull/2",
	)

	lines = [
		ReleaseNotesLine(original_line="", change=pr1, sentence="Added feature"),
		ReleaseNotesLine(original_line="", change=pr2, sentence="Fixed bug"),
	]

	release_notes = ReleaseNotes(lines=lines)

	# Test with grouping disabled (or not provided)
	output = release_notes.serialize()

	# Should not have section headers
	assert "## Features" not in output
	assert "## Bug Fixes" not in output

	# Should be flat list
	assert "* Added feature" in output
	assert "* Fixed bug" in output


def test_new_contributors_preserved_with_grouping():
	"""Test that New Contributors section is preserved when grouping is enabled."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="test_org",
		name="test_repo",
		url="https://api.github.com/repos/test_org/test_repo",
		html_url="https://github.com/test_org/test_repo",
	)

	# Create a regular PR
	feat_pr = PullRequest(
		github=github,
		repository=repo,
		id=1,
		title="feat: add new feature",
		body="",
		html_url="https://github.com/test_org/test_repo/pull/1",
	)

	fix_pr = PullRequest(
		github=github,
		repository=repo,
		id=2,
		title="fix: fix bug",
		body="",
		html_url="https://github.com/test_org/test_repo/pull/2",
	)

	# Create release notes with PRs and new contributor lines
	lines = [
		ReleaseNotesLine(original_line="", change=feat_pr, sentence="Added new feature"),
		ReleaseNotesLine(original_line="", change=fix_pr, sentence="Fixed bug"),
		ReleaseNotesLine(
			original_line="* @newuser made their first contribution in https://github.com/test_org/test_repo/pull/1",
			is_new_contributor=True,
		),
		ReleaseNotesLine(
			original_line="* @anotheruser made their first contribution in https://github.com/test_org/test_repo/pull/3",
			is_new_contributor=True,
		),
	]

	release_notes = ReleaseNotes(lines=lines)

	# Test with grouping enabled
	grouping = GroupingConfig(group_by_type=True)
	output = release_notes.serialize(grouping=grouping)

	# Verify PR sections are created
	assert "## Features" in output
	assert "## Bug Fixes" in output
	assert "Added new feature" in output
	assert "Fixed bug" in output

	# Verify New Contributors section is preserved
	assert "## New Contributors" in output
	assert "@newuser made their first contribution" in output
	assert "@anotheruser made their first contribution" in output

	# Verify New Contributors section comes after the change sections
	lines_output = output.split("\n")
	if "## Features" in output:
		feat_idx = lines_output.index("## Features")
		new_contrib_idx = lines_output.index("## New Contributors")
		assert new_contrib_idx > feat_idx, "New Contributors should come after change sections"


def test_new_contributors_without_grouping():
	"""Test that New Contributors lines work correctly without grouping."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="test_org",
		name="test_repo",
		url="https://api.github.com/repos/test_org/test_repo",
		html_url="https://github.com/test_org/test_repo",
	)

	feat_pr = PullRequest(
		github=github,
		repository=repo,
		id=1,
		title="feat: add feature",
		body="",
		html_url="https://github.com/test_org/test_repo/pull/1",
	)

	lines = [
		ReleaseNotesLine(original_line="", change=feat_pr, sentence="Added feature"),
		ReleaseNotesLine(
			original_line="* @newuser made their first contribution in https://github.com/test_org/test_repo/pull/1",
			is_new_contributor=True,
		),
	]

	release_notes = ReleaseNotes(lines=lines)

	# Test without grouping
	output = release_notes.serialize()

	# Should preserve new contributor line in flat list
	assert "Added feature" in output
	assert "@newuser made their first contribution" in output


def test_breaking_changes_section():
	"""Test that breaking changes are grouped in their own section."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="test_org",
		name="test_repo",
		url="https://api.github.com/repos/test_org/test_repo",
		html_url="https://github.com/test_org/test_repo",
	)

	# Create PRs with breaking changes
	breaking_feat_pr = PullRequest(
		github=github,
		repository=repo,
		id=1,
		title="feat!: breaking feature change",
		body="",
		html_url="https://github.com/org/repo/pull/1",
	)

	breaking_fix_pr = PullRequest(
		github=github,
		repository=repo,
		id=2,
		title="fix(api)!: breaking API fix",
		body="",
		html_url="https://github.com/org/repo/pull/2",
	)

	# Regular PRs
	feat_pr = PullRequest(
		github=github,
		repository=repo,
		id=3,
		title="feat: regular feature",
		body="",
		html_url="https://github.com/org/repo/pull/3",
	)

	fix_pr = PullRequest(
		github=github,
		repository=repo,
		id=4,
		title="fix: regular fix",
		body="",
		html_url="https://github.com/org/repo/pull/4",
	)

	# Create release notes
	lines = [
		ReleaseNotesLine(original_line="", change=breaking_feat_pr, sentence="Breaking feature change"),
		ReleaseNotesLine(original_line="", change=breaking_fix_pr, sentence="Breaking API fix"),
		ReleaseNotesLine(original_line="", change=feat_pr, sentence="Regular feature"),
		ReleaseNotesLine(original_line="", change=fix_pr, sentence="Regular fix"),
	]

	release_notes = ReleaseNotes(lines=lines)

	# Test with grouping enabled
	grouping = GroupingConfig(group_by_type=True)
	output = release_notes.serialize(grouping=grouping)

	# Verify breaking changes section exists
	assert "## Breaking Changes" in output

	# Verify other sections exist
	assert "## Features" in output
	assert "## Bug Fixes" in output

	# Verify items are in correct sections
	lines_output = output.split("\n")
	breaking_section_start = lines_output.index("## Breaking Changes")
	feat_section_start = lines_output.index("## Features")
	fix_section_start = lines_output.index("## Bug Fixes")

	# Breaking changes should come first
	assert breaking_section_start < feat_section_start
	assert breaking_section_start < fix_section_start

	# Breaking changes should be in Breaking Changes section
	breaking_text = "\n".join(lines_output[breaking_section_start:feat_section_start])
	assert "Breaking feature change" in breaking_text
	assert "Breaking API fix" in breaking_text

	# Regular changes should NOT be in Breaking Changes section
	assert "Regular feature" not in breaking_text
	assert "Regular fix" not in breaking_text

	# Regular changes should be in their respective sections
	features_text = "\n".join(lines_output[feat_section_start:fix_section_start])
	assert "Regular feature" in features_text

	fixes_text = "\n".join(lines_output[fix_section_start:])
	assert "Regular fix" in fixes_text


def test_breaking_changes_without_grouping():
	"""Test that breaking changes appear normally when grouping is disabled."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="test_org",
		name="test_repo",
		url="https://api.github.com/repos/test_org/test_repo",
		html_url="https://github.com/test_org/test_repo",
	)

	breaking_pr = PullRequest(
		github=github,
		repository=repo,
		id=1,
		title="feat!: breaking change",
		body="",
		html_url="https://github.com/org/repo/pull/1",
	)

	regular_pr = PullRequest(
		github=github,
		repository=repo,
		id=2,
		title="feat: regular change",
		body="",
		html_url="https://github.com/org/repo/pull/2",
	)

	lines = [
		ReleaseNotesLine(original_line="", change=breaking_pr, sentence="Breaking change"),
		ReleaseNotesLine(original_line="", change=regular_pr, sentence="Regular change"),
	]

	release_notes = ReleaseNotes(lines=lines)

	# Test without grouping
	output = release_notes.serialize()

	# Should not have section headers
	assert "## Breaking Changes" not in output
	assert "## Features" not in output

	# Both should appear as flat list
	assert "Breaking change" in output
	assert "Regular change" in output


def test_breaking_changes_with_filtering():
	"""Test that breaking changes respect filtering rules."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="test_org",
		name="test_repo",
		url="https://api.github.com/repos/test_org/test_repo",
		html_url="https://github.com/test_org/test_repo",
	)

	# Breaking chore (should be filtered)
	breaking_chore_pr = PullRequest(
		github=github,
		repository=repo,
		id=1,
		title="chore!: breaking chore change",
		body="",
		html_url="https://github.com/org/repo/pull/1",
	)

	# Breaking feat (should be included)
	breaking_feat_pr = PullRequest(
		github=github,
		repository=repo,
		id=2,
		title="feat!: breaking feature",
		body="",
		html_url="https://github.com/org/repo/pull/2",
	)

	lines = [
		ReleaseNotesLine(original_line="", change=breaking_chore_pr, sentence="Breaking chore"),
		ReleaseNotesLine(original_line="", change=breaking_feat_pr, sentence="Breaking feature"),
	]

	release_notes = ReleaseNotes(lines=lines)

	# Test with grouping and filtering
	grouping = GroupingConfig(group_by_type=True)
	output = release_notes.serialize(exclude_change_types={"chore"}, grouping=grouping)

	# Breaking chore should be filtered
	assert "Breaking chore" not in output

	# Breaking feature should be included
	assert "## Breaking Changes" in output
	assert "Breaking feature" in output


def test_group_by_type_keeps_full_changelog_line():
	"""The grouped output keeps the compare URL, so the previous tag can be read from the rewritten body."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="test_org",
		name="test_repo",
		url="https://api.github.com/repos/test_org/test_repo",
		html_url="https://github.com/test_org/test_repo",
	)
	fix_pr = PullRequest(
		github=github,
		repository=repo,
		id=1,
		title="fix: fix bug",
		body="",
		html_url="https://github.com/test_org/test_repo/pull/1",
	)
	full_changelog = "**Full Changelog**: https://github.com/test_org/test_repo/compare/v1.0.0...v1.1.0"
	lines = [
		ReleaseNotesLine(original_line="## What's Changed"),
		ReleaseNotesLine(original_line="", change=fix_pr, sentence="Fixed bug"),
		ReleaseNotesLine(original_line=""),
		ReleaseNotesLine(original_line=full_changelog),
	]

	output = ReleaseNotes(lines=lines).serialize(grouping=GroupingConfig(group_by_type=True))

	assert full_changelog in output
	assert "## What's Changed" not in output
	assert get_previous_tag_name(output, repo) == "v1.0.0"


def test_group_by_area():
	"""Each change goes to one area, grouped and labeled by type. Areas with more than 3 changes are collapsed."""
	github = GitHubClient("test_token")
	repo = Repository(
		owner="test_org",
		name="test_repo",
		url="https://api.github.com/repos/test_org/test_repo",
		html_url="https://github.com/test_org/test_repo",
	)

	def make_line(pr_id: int, title: str, labels: set[str] | None = None) -> ReleaseNotesLine:
		pr = PullRequest(
			github=github,
			repository=repo,
			id=pr_id,
			title=title,
			body="",
			html_url=f"https://github.com/test_org/test_repo/pull/{pr_id}",
			author="dev",
			labels=labels,
		)
		return ReleaseNotesLine(original_line="", change=pr, sentence=f"Change {pr_id}")

	full_changelog = "**Full Changelog**: https://github.com/test_org/test_repo/compare/v1.0.0...v1.1.0"
	new_contributor = "* @someone made their first contribution in https://github.com/test_org/test_repo/pull/99"
	lines = [
		ReleaseNotesLine(original_line="## What's Changed"),
		make_line(1, "fix(stock): scope wins over labels", {"accounts", "stock"}),
		make_line(2, "feat(stock): visible feature", {"stock"}),
		make_line(3, "fix: single label", {"accounts", "released"}),
		make_line(4, "fix: several labels", {"accounts", "selling"}),
		make_line(5, "fix: no area"),
		make_line(6, "fix(balance sheet report): unknown scope, falls back to label", {"accounts"}),
		make_line(7, "feat(stock)!: breaking change", {"stock"}),
		make_line(8, "chore(stock): excluded type", {"stock"}),
		make_line(9, "perf(stock): performance change", {"stock"}),
		make_line(10, "fix(accounts): fourth accounts fix"),
		make_line(11, "fix(accounts): fifth accounts fix"),
		make_line(12, "fix(selling): only selling fix"),
		ReleaseNotesLine(original_line=new_contributor, is_new_contributor=True),
		ReleaseNotesLine(original_line=full_changelog),
	]

	output = ReleaseNotes(lines=lines).serialize(
		exclude_change_types={"chore"},
		grouping=GroupingConfig(group_by_area=True),
		repo="frappe/erpnext",
	)

	expected = (
		"""## Breaking Changes
* Change 7 (https://github.com/test_org/test_repo/pull/7)

## General

Bug Fixes

* Change 4 (https://github.com/test_org/test_repo/pull/4)
* Change 5 (https://github.com/test_org/test_repo/pull/5)

## Accounts

<details>
<summary>Bug Fixes (4)</summary>

* Change 3 (https://github.com/test_org/test_repo/pull/3)
* Change 6 (https://github.com/test_org/test_repo/pull/6)
* Change 10 (https://github.com/test_org/test_repo/pull/10)
* Change 11 (https://github.com/test_org/test_repo/pull/11)

</details>

## Selling

Bug Fixes

* Change 12 (https://github.com/test_org/test_repo/pull/12)

## Stock

Features

* Change 2 (https://github.com/test_org/test_repo/pull/2)

Bug Fixes

* Change 1 (https://github.com/test_org/test_repo/pull/1)

Performance Improvements

* Change 9 (https://github.com/test_org/test_repo/pull/9)

## New Contributors
"""
		+ new_contributor
		+ "\n\n"
		+ full_changelog
		+ "\n\n**Authors**: @dev"
	)

	assert output == expected
	assert get_previous_tag_name(output, repo) == "v1.0.0"


def test_group_by_area_takes_precedence_over_group_by_type():
	github = GitHubClient("test_token")
	repo = Repository(owner="o", name="r", url="", html_url="https://github.com/o/r")
	pr = PullRequest(
		github=github, repository=repo, id=1, title="feat(stock): new report", body="", html_url="https://x/1"
	)
	lines = [ReleaseNotesLine(original_line="", change=pr, sentence="Adds a report")]

	output = ReleaseNotes(lines=lines).serialize(
		grouping=GroupingConfig(group_by_type=True, group_by_area=True), repo="frappe/erpnext"
	)

	assert "## Stock" in output
	assert "## Features" not in output


def test_group_by_area_without_areas_for_repo():
	"""The ERPNext areas only apply to ERPNext. Other repos without own areas put every change in "General"."""
	github = GitHubClient("test_token")
	repo = Repository(owner="o", name="r", url="", html_url="https://github.com/o/r")
	pr = PullRequest(
		github=github, repository=repo, id=1, title="feat(stock): new report", body="", html_url="https://x/1"
	)
	lines = [ReleaseNotesLine(original_line="", change=pr, sentence="Adds a report")]

	output = ReleaseNotes(lines=lines).serialize(grouping=GroupingConfig(group_by_area=True), repo="o/r")

	assert "## General" in output
	assert "## Stock" not in output


def test_bots_are_not_credited():
	def get_line(number: int, author: str, reviewer: str) -> ReleaseNotesLine:
		pr = PullRequest(
			github=GitHubClient("test"),
			repository=Repository("acme", "app", "url", "html_url"),
			id=number,
			title="fix: something",
			body="",
			html_url=f"https://example.com/{number}",
			author=author,
		)
		pr.reviewers = {reviewer}
		return ReleaseNotesLine(original_line="", change=pr, sentence="Fixed something")

	notes = ReleaseNotes([get_line(1, "dev", "some-app[bot]"), get_line(2, "other-app[bot]", "acme-ci")])

	# An empty set does not bring them back
	result = notes.serialize(exclude_authors=set())
	assert "**Authors**: @dev\n" in result
	assert result.endswith("**Reviewers**: @acme-ci")

	assert "Reviewers" not in notes.serialize(exclude_authors={"acme-ci"})
