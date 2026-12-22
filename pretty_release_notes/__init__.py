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
	CompositeProgressReporter,
	NullProgressReporter,
	ProgressEvent,
	ProgressReporter,
)
from .generator import IncompleteReleaseNotesError

__version__ = version("pretty-release-notes")

__all__ = [
	# Client classes
	"ReleaseNotesBuilder",
	"ReleaseNotesClient",
	# Errors
	"IncompleteReleaseNotesError",
	# Configuration
	"ReleaseNotesConfig",
	"GitHubConfig",
	"LLMConfig",
	"OpenAIConfig",
	"DatabaseConfig",
	"FilterConfig",
	# Progress reporting
	"ProgressReporter",
	"ProgressEvent",
	"NullProgressReporter",
	"CompositeProgressReporter",
]
