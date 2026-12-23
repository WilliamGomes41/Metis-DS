"""HTTP Origin rules for console commands, MCP and the view-check worker."""
from collections.abc import Mapping
from urllib.parse import urlsplit


def configured_origin(trusted_origin: str | None) -> str:
    if trusted_origin is None:
        return ""
    parsed = urlsplit(str(trusted_origin).strip())
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("console_trusted_origin_invalid")
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _origin(headers: Mapping[str, str]) -> str:
    return headers.get("origin", "")


def console_allows(
    headers: Mapping[str, str], expected: str, *, method: str, path: str, local_origin: str
) -> bool:
    """MCP handles its own origin. Local publishing still requires a same-origin request."""
    if method.upper() not in {"POST", "PUT", "PATCH", "DELETE"}:
        return True
    if path == "/mcp":
        return True
    if not expected and (path.startswith("/publish/") or path in {"/raad/sessies", "/raad/opdrachten", "/raad/transcriptie"}):
        expected = local_origin.lower()
    return not expected or _origin(headers).strip().lower().rstrip("/") == expected


def mcp_allows(headers: Mapping[str, str], public_origin: str) -> bool:
    """Bearer clients can omit Origin. Browser clients must supply an exact allowed origin."""
    supplied = _origin(headers)
    return not supplied or supplied in {public_origin, "https://chatgpt.com"}


def view_check_allows(headers: Mapping[str, str], worker_origin: str) -> bool:
    """Require the exact configured worker origin, including in local development."""
    return _origin(headers) == worker_origin
