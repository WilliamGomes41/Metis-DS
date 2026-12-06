VERIFIED
Claim: V02 — Na definitieve goedkeuring staat het KO na herladen niet in de Review-inventaris en precies één keer in Publiceren.

Evidence:
test_smetten_exception_survives_human_annotation_build_and_review: baseline=FAILED (KO nog in inventaris), treatment=PASSED (inventaris 0, Publiceren 1 met objectversie, ook na herstart), threshold=Review 0, Publiceren 1
Baseline: ef579dd52d (code) met tests van 9a7057e. Treatment: main 9a7057e.

Reasoning:
Dezelfde testcode en PostgreSQL-server voor beide kanten; alleen src/ verschilt. De treatment controleert ook herhaald laden (count == 1).
