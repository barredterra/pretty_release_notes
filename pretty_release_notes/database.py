import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from csv import DictReader, DictWriter
from pathlib import Path
from typing import Protocol

from .models.repository import Repository


class SummaryCache(Protocol):
	"""Store for generated summaries. Implement this to keep them in your own database.

	All methods are called in the thread that called `generate_release_notes`.
	"""

	def get_sentence(self, repository: Repository, key: str) -> str | None:
		"""Return the latest summary for this key, or None."""
		...

	def store_sentence(self, repository: Repository, key: str, sentence: str) -> None:
		"""Store a new summary. `key` is a PR number or a commit SHA."""
		...


class CSVDatabase:
	columns = ["owner", "repo", "pr_no", "sentence"]

	def __init__(self, path: Path):
		self.path = path

	def get_sentence(self, repository: Repository, key: str) -> str | None:
		if not self.path.exists():
			return None

		sentence = None
		with open(self.path) as f:
			reader = DictReader(f, fieldnames=self.columns)
			for row in reader:
				if row["owner"] == repository.owner and row["repo"] == repository.name and row["pr_no"] == key:
					sentence = row["sentence"]

		return sentence

	def store_sentence(self, repository: Repository, key: str, sentence: str) -> None:
		write_header = not self.path.exists()
		with open(self.path, "a") as f:
			writer = DictWriter(f, self.columns)

			if write_header:
				writer.writeheader()

			writer.writerow(
				{
					"owner": repository.owner,
					"repo": repository.name,
					"pr_no": key,
					"sentence": sentence,
				}
			)

	def delete_sentence(self, repository: Repository, key: str) -> None:
		with open(self.path) as f:
			reader = DictReader(f, fieldnames=self.columns)
			rows = [
				row
				for row in reader
				if row["owner"] != repository.owner or row["repo"] != repository.name or row["pr_no"] != key
			]

		with open(self.path, "w") as f:
			writer = DictWriter(f, self.columns)
			writer.writeheader()
			writer.writerows(rows)


class SQLiteDatabase:
	"""SQLite cache with one connection. Use it only in the thread that created it."""

	def __init__(self, path: Path):
		self.connection = sqlite3.connect(path)
		self.connection.execute(
			"CREATE TABLE IF NOT EXISTS sentences (owner TEXT, repo TEXT, pr_no TEXT, sentence TEXT)"
		)
		self.connection.execute("CREATE INDEX IF NOT EXISTS idx_owner_repo_pr_no ON sentences (owner, repo, pr_no)")

	def close(self) -> None:
		self.connection.close()

	def get_sentence(self, repository: Repository, key: str) -> str | None:
		row = self.connection.execute(
			"SELECT sentence FROM sentences WHERE owner = ? AND repo = ? AND pr_no = ? ORDER BY rowid DESC LIMIT 1",
			(repository.owner, repository.name, key),
		).fetchone()
		return row[0] if row else None

	def store_sentence(self, repository: Repository, key: str, sentence: str) -> None:
		# Commit at once: other processes can use the same file, and an interrupted run keeps the summary
		with self.connection:
			self.connection.execute(
				"INSERT INTO sentences (owner, repo, pr_no, sentence) VALUES (?, ?, ?, ?)",
				(repository.owner, repository.name, key, sentence),
			)

	def delete_sentence(self, repository: Repository, key: str) -> None:
		with self.connection:
			self.connection.execute(
				"DELETE FROM sentences WHERE owner = ? AND repo = ? AND pr_no = ?",
				(repository.owner, repository.name, key),
			)


@contextmanager
def open_db(db_type: str, db_name: str) -> Iterator[SummaryCache]:
	"""Open the configured cache file and close it at the end of the `with` block."""
	db_path = Path(db_name)

	# If path is relative (not absolute), use ~/.pretty-release-notes/ as base directory
	if not db_path.is_absolute():
		base_dir = Path.home() / ".pretty-release-notes"
		base_dir.mkdir(parents=True, exist_ok=True)
		db_path = base_dir / db_name

	if db_type == "csv":
		yield CSVDatabase(db_path.with_suffix(".csv"))
	elif db_type == "sqlite":
		with closing(SQLiteDatabase(db_path.with_suffix(".sqlite"))) as db:
			yield db
	else:
		raise ValueError(f"Invalid database type: {db_type}")
