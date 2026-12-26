"""HTTP status selection only. Routes own the response body and headers."""


def console_error_status(code: str, *, fallback: int = 400) -> int:
    if code in {"not_authenticated", "invalid_credentials"}:
        return 401
    if "role_required" in code or code in {"entra_access_denied", "entra_local_auth_disabled"}:
        return 403
    return fallback


def annotation_error_status(code: str, *, fallback: int) -> int:
    if code == "reviewer_not_named_on_snapshot":
        return 403
    if code in {"annotation_suggestion_stale", "annotation_representation_stale",
                "annotation_objects_stale", "annotation_client_contract_stale"}:
        return 409
    return console_error_status(code, fallback=fallback)
