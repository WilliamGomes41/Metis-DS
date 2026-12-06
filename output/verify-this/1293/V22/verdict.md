VERIFIED
Claim: V22 — Oude Documentdiagnose-links landen op bruikbaar bewijs; de oude HTML-route verwijst door.

Evidence:
publication_entry_inventory diagnosis_html in src/: baseline=20, treatment=1 (alleen de route-registratie met redirect); diagnosis_label 7 -> 0; redirect- en bookmarktests: baseline=FAILED, treatment=PASSED; threshold=0 callers buiten de route-registratie, 30x
Baseline: ef579dd52d (code) met tests van 9a7057e. Treatment: main 9a7057e.

Reasoning:
Inventaris met hetzelfde commando op beide refs. De browserproef voor desktop en mobiel draait in CI (job browser) en was groen op main.
