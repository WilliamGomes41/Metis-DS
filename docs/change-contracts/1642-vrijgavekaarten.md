# MET-364 · Onleesbare vrijgavegegevens

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no
Promise: Bij een onleesbare vrijgavestatus ziet de uitgever hoe die kan herstellen en kan die geen onvolledige selectie bevestigen.
Proof: [Acceptatieproeven](1642-agent-proof.json) · [PostgreSQL-routetests](../../tests/test_publish_knowledge_object_postgres.py) · [Registratie #1642](https://github.com/WilliamGomes41/Metis-DS/issues/1642)

## Oorzaak en begrenzing

Bij een leesfout zonder bevestigingskeuze hield de pagina de eerder berekende gereedheid. Omdat de bundelkeuze al was aangezet, telde een ontbrekende lijst met conflicten mee als een lege lijst. Een fout bij het ophalen van voorgangers kon na de voorbereiding van een vrijgave optreden.

De geselecteerde kaart gebruikt bij die fouten dezelfde melding en verzoekdiagnostiek als bij een onleesbaar publicatieoverzicht. De kaart laat dan geen vrijgaveformulieren zien. De specifieke uitleg bij een afgewezen voorvertoning blijft beschikbaar. Verversen leest de actuele gegevens opnieuw. De bestaande beoordeling, publicatievoorwaarden, registratie en controles bij indienen blijven ongewijzigd.

## Controle

- AC1 toetst beide fouttypen bij het ophalen van kaarten en bundelconflicten. Per verzoek verschijnt één afgehandelde fout in de diagnostiek en geen technische fouttekst in de pagina.
- AC2 onderbreekt de keuze van een voorganger bij een nieuwe bronversie en controleert vervolgens de reguliere vervanging.
- AC3 vergelijkt ontbrekende gegevens met een geldige lege lijst en een werkelijk ingetrokken vrijgave. Ook een eerder voorbereide bundel moet bij een conflict geweigerd worden.

## Weergave bij een onleesbare bundel

Chromium toonde de gerenderde GET met synthetische testgegevens en de bestaande console-stijlen op 390 × 844 en 1440 × 900 pixels. Op beide schermen verschenen ‘Publicatiestatus onbekend’ en het verversadvies zonder horizontale overloop. Er was geen vrijgaveformulier. De proef gebruikte lokaal opgeslagen HTML van de route. De controles bij het indienen lopen via de PostgreSQL-routetests.
