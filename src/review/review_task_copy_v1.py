"""Reviewer-facing names and guidance per review task, shared by Review pages."""

from __future__ import annotations


APPLICABILITY_QUESTION = "Is dit toepasbaar?"

REVIEW_TASK_COPY = {
    "structure": ("Paden controleren", "Controleer de paden van de beslisboom"),
    "contextual": (
        "Per kennisobject beoordelen",
        "Controleer ieder kennisobject aan de hand van de bron en de voorwaarden, uitzonderingen of onderbouwing die erbij horen.",
    ),
    "batch": (
        "Vergelijkbare kennisobjecten samen bevestigen",
        "Controleer elk kennisobject in de groep voordat je je selectie samen bevestigt.",
    ),
    "second_review": (
        "Tweede beoordeling",
        "Beoordeel onafhankelijk exact dezelfde goedgekeurde objectversie",
    ),
    "disposition": (
        "Bronpassages afhandelen",
        "Bepaal wat met de nog open bronpassages moet gebeuren",
    ),
}
