"""Domain errors. Each maps to one clear, user-facing failure."""


class AppError(Exception):
    """Base class for expected failures."""


class ModelUnavailable(AppError):
    """Ollama is not running, or a required model is not installed."""


class ModelOutputError(AppError):
    """The model did not return output matching the requested schema."""


class BudgetExceeded(AppError):
    """An execution limit would be exceeded by the next operation."""


class UnsafeQuery(AppError):
    """Generated SQL failed validation."""


class ToolError(AppError):
    """A retrieval tool failed."""


class IngestionError(AppError):
    """A document could not be processed."""
