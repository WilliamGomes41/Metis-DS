# Eerdere vormingsuitvoer op het Vormingsoverzicht

Change class: B
Promise: het overzicht toont dezelfde vervolgactie voor een bronversie zonder het volledige document te lezen.
Proof: de PostgreSQL-proef voor ontvangen bronnen vergelijkt de actie met en zonder replay vóór en na activering van compacte opslag, en inspecteert alle overzichtsquery’s.
Touches lifecycle invariants: no
Rewrite risk: none

De bestaande trigger onderhoudt `source_selection_summary.has_semantic_replay` in dezelfde transactie als de bronschrijfoperatie. Opslagvorm 0 gebruikt de oorspronkelijke `semantic_replay`. Opslagvorm 1 gebruikt de actuele replayverwijzing in `document_inputs.refs`, ook wanneer de oorspronkelijke documentpayload leeg is. Een ontbrekende sleutel, JSON-null of leeg object betekent dat er geen replay is. De bestaande registratie van kennisobjecten en voorbereidingspogingen blijft afzonderlijk bepalend voor de kaart. Het overzicht kan deze indicatie alleen lezen.

## Uitrol en herstel

1. Houd de vorige applicatie actief en pas de geregistreerde migraties tot en met `049_source_summary_replay.sql` toe. Migratie 049 vervangt de bestaande triggerfunctie en laat historische rijen ongemoeid. De vorige applicatie kan de aanvullende sleutel in een samenvatting met schemaversie 1 lezen.
2. Voer met de nieuwe versie van het script `python scripts/backfill_source_selection_summary.py` uit om de achterstand te tellen. Gebruik daarna `--apply --batch-size 32`. Elke batch commit afzonderlijk. Een vergrendelde rij telt mee voor `remaining` en is bij een volgende uitvoering weer beschikbaar.
3. Schakel naar de nieuwe lezer zodra de dry-run `remaining: 0` meldt. Een ontbrekende of ongeldige indicatie meldt dat de samenvatting moet worden aangevuld. Een GET doet geen herstelwrites.
4. Bij een applicatierollback blijft migratie 049 geïnstalleerd. De vorige lezer en de huidige schrijvers werken op dezelfde onderliggende gegevens. De backfill kan vanuit de oude of deels aangevulde stand hervatten.
