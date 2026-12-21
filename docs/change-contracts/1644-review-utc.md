# MET-366 · Eén beslismoment voor de eerste review

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no
Promise: De eerste beoordeling en het bijbehorende bewijs vermelden dezelfde UTC-dag, ook als het opslaan tot na middernacht duurt.
Proof: [Acceptatieproeven](../../tests/test_review_utc.py) · [registratie #1644](https://github.com/WilliamGomes41/Metis-DS/issues/1644) · [MET-366](https://linear.app/metis-phoenix/issue/MET-366)

## Afbakening

Voor een beoordeelbare versie bepaalt de toegewezen reviewer het besluit. Na de bestaande controles in `apply_review_decision` levert `utc_clock` één tijdstip voor het nieuwe besluit, de eventuele relatiebevestiging en de goedkeuringsbinding. `_apply_review_state` neemt de opgegeven datum over in `validation_date`. Alleen bij ontbrekende datums gebruikt deze functie de UTC-dag van de aanroep. Het auditlog behoudt zijn eigen registratietijd.

De bestaande PostgreSQL-transactie bewaart versie, bindingen en bewijs samen of draait ze bij fouten terug. De revisiecontrole weigert achterhaalde opdrachten. Een identieke herhaling behoudt het eerste resultaat, ook na herstart op een volgende dag. Inhoud, autorisatie, publicatievoorwaarden en historisch bewijs blijven ongemoeid. Er is geen migratie.
