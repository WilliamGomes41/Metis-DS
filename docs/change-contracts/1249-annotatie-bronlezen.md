# Stabiel bronlezen tijdens annoteren

- Change class: B
- Promise: onderzoekers lezen en navigeren door de bron terwijl de bediening en het beschikbare voorstel bruikbaar blijven.
- Proof: de Chromium-proef leest een synthetische PDF via de bestaande HTTP-routes en PostgreSQL op desktop en mobiel.
- Touches lifecycle invariants: no
- Rewrite risk: none

## Leespad

De bestaande annotatieroute controleert toegang en leest een venster uit de vastgelegde bronextractie. `annotation_editor_read_v1.window` gebruikt dezelfde versiecontrole en laadgrens. Bij doorlezen kan `annotation_source_window_v1.page` over sectiegrenzen heen lezen. Teruglezen eindigt bij de eerste al geladen passage. Een directe link leest binnen de doelsectie.

De HTML bewaart de bronankers en geeft paginagrenzen en PDF-inhoudsopgave aan. De editor voegt aansluitende vensters samen en bewaart de leespositie, de toestand van de uitklapbare inhoudsopgave en het open voorstel tijdens navigatie. De paginakeuze volgt het eerste zichtbare paginavak onder de werkbalk. Een vervolgactie kan een gesloten inhoudsopgave passeren via opeenvolgende begrensde verzoeken.

De verandering betreft de leesprojectie en tijdelijke browserstaat. Bronidentiteit, extractie, selectie-offsets en opgeslagen annotaties blijven bij hun bestaande eigenaren. Het voorstel kan worden overgenomen of afgewezen en een expliciete bronselectie volgt de bestaande kaartstroom.

## Verificatie

De browserproef controleert unieke bronankers in bronvolgorde, vooruit en terug laden, openen en gesloten laten van de PDF-inhoudsopgave, paginakeuze, desktopscroll, mobiele bediening en behoud van het voorstel. Bestaande proeven controleren directe links, toegangscontrole, toetsenbordselectie en kaartgedrag. Praktijkacceptatie met de gemelde bron volgt na vrijgave.

## Besluiten (GO projectlead, datum)

William wees #1249 op 2 december 2026 toe aan Metis Engineer voor verificatie en een gekoppelde PR. De merge- en vrijgavebesluiten volgen de bestaande gates.
