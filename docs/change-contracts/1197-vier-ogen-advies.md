# #1197 — Vier ogen als advies; de uploader beslist

Change class: A. Het besluit raakt welke goedkeuringen publicatie autoriseren.
Rewrite risk: high, voor de uitvoering. Deze eerste deelslice wijzigt alleen de norm in `PROTOCOL.md` (4.5.0), zonder runtimegedrag.
Promise: de uploader bepaalt bij het inleveren wie beoordeelt en of vier ogen geldt, ook bij risicovolle inhoud. Metis signaleert hoog risico, risicovelden en bevestigde uitzonderingen, en geeft dan een advies dat niet bindend is.
Proof (deze deelslice): `tests/test_protocol_v4_governance.py` bewaakt de nieuwe tekst van §6.3, de expliciete open uitvoering en de bytegelijke v4.4.0-snapshot.

## Besluiten (GO projectlead, 2026-11-28)

1. Vier ogen bij risicovolle inhoud wordt een advies van Metis, niet bindend. De uploader beslist.
2. Dat geldt voor hoog risico, aanwezige risicovelden én een bevestigd type uitzondering.
3. Een document dat nu alleen vanwege de inhoudsregel op een tweede goedkeuring wacht, kan na de wijziging met de door de uploader gekozen goedkeuringen door. De regel geldt bij het lezen.
4. Bij Publicatie blijft een niet-blokkerende melding zichtbaar als het advies niet is gevolgd.
5. Gepubliceerde releases blijven ongewijzigd. Ze worden opnieuw gecontroleerd volgens de regel waaronder ze zijn gepubliceerd.

Deze besluiten vervangen besluit 3 en de regel "Content-bound four eyes MUST hold under every configuration" uit [review-approvals-v2](review-approvals-v2.md) (besluit van 2026-10-23). Volgens de projectlead was het nooit de bedoeling de keuze bij de mens weg te halen.

## Deelslices

| Deel | Inhoud | Status |
| --- | --- | --- |
| 1. Norm | Protocol 4.5.0 §6.3 als advies, met de open uitvoering expliciet in §6.3. v4.4.0-snapshot. Runtimeversie 4.5.0. | Deze PR |
| 2. Uitvoering | De vier-ogenregel in de code, adviesweergave in Review en Publicatie, tests, adversariële review. Opdracht staat op #1197. | Open |

## Bewijsgrens

Tot deel 2 is gemerged, dwingt de code de regel van 4.4.0 af: inhoudsgebonden vier ogen is verplicht. Die afwijking is strenger dan de norm, dus er vervalt geen review- of publicatievoorwaarde. Nieuwe releases dragen protocolversie 4.5.0; hun reviewbewijs voldoet ook aan de strengere regel.
