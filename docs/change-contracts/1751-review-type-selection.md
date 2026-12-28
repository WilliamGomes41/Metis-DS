# MET-430 · Typekeuze bij individuele beoordeling en batchreview

Change class: C
Promise: Regressietests tonen welk type Review gebruikt voor routering, bevestiging en opslag en wanneer een batch integraal wordt geweigerd.
Proof: Vier proeven toetsen de typekeuze, de voorrang van menselijke classificatie, weigering zonder deelresultaat en de individuele reviewbindingen in PostgreSQL.
Touches lifecycle invariants: no
Rewrite risk: none

[Linear](https://linear.app/metis-phoenix/issue/MET-430) · [GitHub #1751](https://github.com/WilliamGomes41/Metis-DS/issues/1751) · [Toetslijst](1751-agent-proof.json)

## Uitkomst

De oorspronkelijke casus werkt zoals bedoeld. Een kennisbevinding vraagt individuele beoordeling. Bij bevestiging wordt `factual_finding` volgens [de toelatingsregel](../../src/vorming/admission_gate_v1.py#L189-L193) een `explanation`. De annotatie en het voorstel blijven bewaard. De [proef met echte annotatie en synthetische bron](../../tests/test_annotation_finding_postgres.py#L171-L196) doorloopt de reviewpagina, herstart, publicatie en teruglezing.

Twee geforceerde invoerconflicten geven wel afwijkende uitkomsten. De [regressieproeven](../../tests/test_v233_product_proportionate_review.py) leggen vast wat op `fff5554b` gebeurt. De twee gemarkeerde reproducties moeten bij herstel veranderen. Dit onderzoek wijzigt geen productcode of publicatievoorwaarden.

## Voorstel, route en bevestiging

Bij een ongeclassificeerd object leest [routering](../../src/review/review_object_kind_v1.py) het objectvoorstel. De [individuele kaart](../../src/review/review_assessment_v1.py#L125-L133) gebruikt eerst het toelatingsvoorstel als beide voorstellen bestaan. De [batchopdracht](../../src/review/proportionate_review_v1.py#L312-L351) toetst eerst de taak en groepeert daarna op bevestigingstype.

| Objectvoorstel | Toelatingsvoorstel | Werkelijke route | Individuele kaart | Conclusie |
| --- | --- | --- | --- | --- |
| definition | definition | batch | definition | Beide routes slaan definition op |
| explanation | explanation | batch | explanation | Beide routes slaan explanation op |
| factual_finding | factual_finding | individueel | explanation | Bedoelde omzetting, batch geweigerd |
| ontbreekt | ontbreekt | individueel | type vereist | Beide opdrachten weigeren |
| ontbreekt | definition | individueel | definition | Alleen toelating opent geen batch |
| definition | ontbreekt | batch | definition | Terugval op objectvoorstel |
| definition | explanation of factual_finding | batch | explanation | Type op de kaart wijkt af van het routeringstype |
| factual_finding | definition | individueel | definition | Objectvoorstel houdt passage uit de batch |
| definition | recommendation | batch | aanvullende gegevens vereist | Batch kan een aanbeveling bevestigen |

[PROTOCOL §6.1](../../PROTOCOL.md#61-exacte-objectbinding) vereist een afzonderlijke beoordeling per exacte objectversie, ook bij batchbediening. AC4 controleert per type één individuele beoordeling en twee batchleden op opgeslagen type, bevestigd type en de geldige koppeling van de beoordelaar aan versie en hash. AC3 biedt eerst een geldig lid aan, gevolgd door een geblokkeerde, onzekere of hoogrisicopassage, een kennisbevinding of een passage zonder voorstel. Ook een open tweede beoordeling na goedkeuring door de eerste beoordelaar blijft buiten de wachtrij. De opdracht weigert steeds vóór de eerste individuele aanroep. Objecten, revisie en beoordelingskoppelingen blijven gelijk.

## Reproductie en gericht herstelvoorstel

Voer met de [lokale testdatabase](../STACK_SETUP_BASELINE.md) `python -m pytest -q tests/test_v233_product_proportionate_review.py tests/test_annotation_finding_postgres.py` uit. De proeven gebruiken geïsoleerde PostgreSQL-gegevens. AC2 en AC4 brengen de volgende combinaties aan na het inlezen van een definitie.

1. **Aanbeveling via een batch (AC4).** Geef twee ongeclassificeerde definities binnen één sectie het toelatingsvoorstel `recommendation` zonder de vereiste betekenisgegevens. Beide staan in het batchformulier. De individuele opdracht weigert de eerste met `recommendation_semantics_required`. De batch slaat voor beide een goedkeuring met type `recommendation` op. Geef dit herstel prioriteit. Laat de gedeelde taakbepaling bij strijdige voorstellen zonder gezaghebbend type individuele beoordeling eisen. Controleer vóór de eerste schrijfactie ook dat het te bevestigen type overeenkomt met de toegestane batchtaak en binnen `definition` en `explanation` valt.
2. **Opgeslagen type zonder bevestiging (AC2).** Geef een opgeslagen `explanation` een oud voorstel `definition`. De batch behoudt `explanation`. Individuele goedkeuring via de compacte kaart schrijft `definition`. Met een expliciet bevestigd type volgen beide routes die bevestiging, zelfs bij een afwijkend opgeslagen type. Leg voor de kaart dezelfde voorrang vast voor een geldige opgeslagen classificatie en laat een typewijziging een expliciete correctie vragen.

De [normale vorming](../../src/vorming/admission_gate_v1.py#L852-L874) neemt een aanwezig objectvoorstel over bij toelating. De testen bewijzen hoe Review met de geforceerde conflicten omgaat. Of bestaande documenten deze toestanden bevatten en of zo'n afwijkende aanbeveling publiceerbaar is, is niet onderzocht.
