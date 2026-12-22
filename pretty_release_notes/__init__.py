"""Pretty Release Notes - Transform GitHub release notes with AI."""

from importlib.metadata import version

# Public API exports for library usage
from .api import ReleaseNotesBuilder, ReleaseNotesClient
from .core.config import (
	DatabaseConfig,
	FilterConfig,
	GitHubConfig,
	LLMConfig,
	OpenAIConfig,
	ReleaseNotesConfig,
)
from .core.interfaces import (
	NullProgressReporter,
	ProgressEvent,
	ProgressReporter,
)
from .core.repository_config import RepositoryConfigError
from .database import SummaryCache
from .generator import IncompleteReleaseNotesError
from .models import Repository

__version__ = version("pretty-release-notes")

__all__ = [
	# Client classes
	"ReleaseNotesBuilder",
	"ReleaseNotesClient",
	# Errors
	"IncompleteReleaseNotesError",
	"RepositoryConfigError",
	# Configuration
	"ReleaseNotesConfig",
	"GitHubConfig",
	"LLMConfig",
	"OpenAIConfig",
	"DatabaseConfig",
	"FilterConfig",
	# Custom cache
	"SummaryCache",
	"Repository",
	# Progress reporting
	"ProgressReporter",
	"ProgressEvent",
	"NullProgressReporter",
]
