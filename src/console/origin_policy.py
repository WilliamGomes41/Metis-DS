"""HTTP Origin rules for console commands, MCP and the view-check worker."""
from urllib.parse import urlsplit

from fastapi import Request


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


def _origin(request: Request) -> str:
    return request.headers.get("origin", "")


def console_allows(request: Request, expected: str) -> bool:
    """MCP handles its own origin. Local publishing still requires a same-origin request."""
    if request.method.upper() not in {"POST", "PUT", "PATCH", "DELETE"}:
        return True
    path = request.url.path.removeprefix(request.scope.get("root_path", ""))
    if path == "/mcp":
        return True
    if not expected and path.startswith("/publish/"):
        expected = f"{request.url.scheme}://{request.url.netloc}".lower()
    return not expected or _origin(request).strip().lower().rstrip("/") == expected


def mcp_allows(request: Request, public_origin: str) -> bool:
    """Bearer clients can omit Origin. Browser clients must supply an exact allowed origin."""
    supplied = _origin(request)
    return not supplied or supplied in {public_origin, "https://chatgpt.com"}


def view_check_allows(request: Request, worker_origin: str) -> bool:
    """Require the exact configured worker origin, including in local development."""
    return _origin(request) == worker_origin
