"""The request-local evidence shared by diagnostics and telemetry."""
from contextvars import ContextVar

CURRENT = ContextVar('metis_request_diagnostics', default=None)
