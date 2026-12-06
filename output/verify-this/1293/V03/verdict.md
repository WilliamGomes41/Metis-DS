VERIFIED
Claim: V03 — Bij een vereiste tweede beoordeling verschijnt het KO pas na de onafhankelijke tweede goedkeuring in Publiceren.

Evidence:
test_correction_preserves_required_independent_ingest_reviewers[two_others, uploader_and_other]: baseline=2 FAILED, treatment=2 PASSED, threshold=vóór tweede besluit 0, erna 1
Baseline: ef579dd52d (code) met tests van 9a7057e. Treatment: main 9a7057e.

Reasoning:
Beide ingestvarianten draaien op native PostgreSQL. Geen skips.
