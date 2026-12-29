"""Read the current extraction and processing configuration."""

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash


def configuration(console):
    from src.vorming.docling_pdf_v1 import enabled
    from src.vorming.attempt_diagnostics_v1 import deployment_identity
    reader = getattr(console, "_processing_configuration_reader", None)
    return {**(reader() if reader else {"mode": "unbound", "model": None}),
            "docling": enabled(), "deployment": deployment_identity()}


def active_configuration(console):
    """RESV-1: the active configuration at a reservation point; fail-closed."""
    try:
        return configuration(console)
    except Exception as error:
        raise ConsoleError("processing_configuration_unavailable") from error


def extractor_contract(kind):
    """Current raw extraction identity, independent of semantic/model policy."""
    if kind == 'boom':
        return 'boom-freeze-v1'
    if kind == 'html':
        from src.vorming.extract_html_v1 import PARSER_VERSION
        return PARSER_VERSION
    from src.vorming.docling_pdf_v1 import enabled
    if enabled():
        from src.vorming.docling_contract_v1 import CONTRACT, DOCLING_VERSION, CORE_VERSION, MODEL_REVISIONS, LAYOUT_PRESET
        return stable_hash({'contract': CONTRACT, 'docling': DOCLING_VERSION,
            'core': CORE_VERSION, 'models': MODEL_REVISIONS, 'layout': LAYOUT_PRESET})
    from src.vorming.extract_pdf_v2 import PARSER_VERSION
    return PARSER_VERSION
