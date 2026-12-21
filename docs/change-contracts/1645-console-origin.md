# MET-369 · Origin bij consoleopdrachten

- Change class: B
- Rewrite risk: none
- Touches lifecycle invariants: no
- Promise: Voor alle vijf publicatieopdrachten weigert de console een ontbrekende of afwijkende Origin voordat de opdracht de publicatiecode bereikt.
- Proof: [HTTP-proeven](../../tests/test_console_origin.py) · [registratie #1645](https://github.com/WilliamGomes41/Metis-DS/issues/1645)

## Gedrag

De [Origin-module](../../src/console/origin_policy.py) leest de header en bepaalt per soort verzoek welke herkomst is toegestaan. De middleware van de console controleert POST, PUT, PATCH en DELETE vóór de router de aanvraag valideert. Met een vaste publieke origin vergelijkt ze de header met die origin, ook wanneer een proxy intern een andere host gebruikt. Azure blijft een expliciete HTTPS-origin vereisen. Hoofdletters en een afsluitende slash maken voor de algemene controle geen verschil.

Zonder vaste origin vereist de lokale console voor de volgende POST-routes het schema en de host van het verzoek, inclusief een eventuele poort.

| Route | Opdracht |
| --- | --- |
| `/publish/document-release` | Document vrijgeven |
| `/publish/document-release/withdraw` | Documentvrijgave intrekken |
| `/publish/knowledge-object` | Kennisobject vrijgeven |
| `/publish/knowledge-object/bundle` | Bundel controleren of vrijgeven |
| `/publish/knowledge-object/withdraw` | Kennisobjectvrijgave intrekken |

Voorheen controleerden alleen de drie objectroutes lokaal de origin. Lokale clients moeten nu ook bij beide documentopdrachten de Origin meesturen. Buiten Publiceren blijft de lokale algemene controle zonder vaste origin uitgeschakeld. Een weigering geeft HTTP 403. De gewone sessie-, rol- en publicatiecontroles blijven van toepassing na een toegestane aanvraag.

## Afzonderlijke contracten

- [MCP](../../tests/test_metis_mcp_v1.py) gebruikt een eigen controle met bearer-authenticatie. De geconfigureerde server accepteert een ontbrekende Origin, de publieke origin of `https://chatgpt.com`.
- [Weergavecontrole](../../tests/test_view_check_postgres.py) vereist bij aanvragen en annuleren bovendien de exacte origin van de worker, ook lokaal. Bij weigering blijft de opgeslagen taak ongewijzigd.

## Verificatie

De architectuurproef doorzoekt de Python-modules onder `src` op rechtstreekse Origin-lezingen buiten de beleidsmodule. Ze herkent letterlijke headernamen bij methodeaanroepen, indexering en aanwezigheidstoetsen. Samengestelde sleutels en willekeurige aliassen vallen buiten de controle.

De routerproef controleert alle geregistreerde muterende routes in de console met geactiveerde objectpublicatie. De publicatieproef onderscheidt een weigering door de middleware van een verlopen of ontbrekende sessie. De [documentproef](../../tests/test_console_publication_c5.py) verstuurt dezelfde bevestigde opdracht als ingelogde uitgever met een verkeerde en een geldige origin en controleert de publicatiestatus.
