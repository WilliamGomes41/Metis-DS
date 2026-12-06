VERIFIED
Claim: V01 — Het change contract bevat de #991-besluiten en vier verifieerbare voorbeelden.

Evidence:
validate_change_contract: baseline=contract afwezig, treatment=exit 0; voorbeelden: baseline=0, treatment=4/4 (één KO, selectie A+C, opvolger A2, afhankelijkheid van C), threshold=exit 0 en 4/4
Baseline: ef579dd52d (code) met tests van 9a7057e. Treatment: main 9a7057e.

Reasoning:
Gemeten met scripts/validate_change_contract.py en tests/test_1293_publiceren_per_kennisobject_doc.py op hetzelfde bestand. Geen confound: de controle is statisch en deterministisch.
