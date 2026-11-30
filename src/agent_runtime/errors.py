"""Exception hierarchy. Every error raised by this package derives from AgentRuntimeError."""


class AgentRuntimeError(Exception):
    """Base class for all runtime errors."""


class InvalidTransitionError(AgentRuntimeError):
    """A lifecycle transition was requested that the state machine does not allow."""


class ToolRegistrationError(AgentRuntimeError):
    """A tool could not be registered (invalid or duplicate name)."""


class ToolNotFoundError(AgentRuntimeError):
    """A policy requested a tool that is not registered."""
