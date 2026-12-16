# Behoud van de lokale inspectieservice

**Besluit voor [MET-281](https://linear.app/metis-phoenix/issue/MET-281), fase C, 16 december 2026.** Behoud de inspectieservice met alle negen routes, de browser en beide modi. De Product API kan de lokale zoekdiagnostiek niet volledig overnemen. Ook is onbekend wie buiten de repository van de service afhankelijk is. Dit besluit maakt de volgende stap mogelijk. Bij het ordenen van scripts blijven de bestaande aanroepen werken.

## Wat de inspecteur laat zien

Start vanuit de projectmap met de serviceafhankelijkheden geïnstalleerd. Gebruik `bash scripts/run_local_service.sh` voor de lokale gegevens of `VVN_SERVICE_MODE=fixture bash scripts/run_local_service.sh` voor de synthetische proef. Open `http://127.0.0.1:8000/`. Het [startscript](../../scripts/run_local_service.sh) gebruikt standaard het loopbackadres. De [CLI](../../src/cli.py) en [Docker](../../deployment/docker/Dockerfile) binden standaard aan alle interfaces. Kies bij direct gebruik `vvn-data-service serve --host 127.0.0.1` of publiceer de containerpoort alleen op loopback. De inspecteur heeft geen eigen gebruikersauthenticatie.

Stel in de synthetische modus de vraag *Hoe vaak moet een DXA-meting tijdens behandeling worden herhaald?* Kies **Zoeken** en daarna **Uitleg**. De hybride zoekstap vindt kandidaten, maar de bewijstoets onthoudt zich van een antwoord. De browser toont bij Uitleg de hybride uitkomst. Controleer in de JSON ook `answerability` voor de uiteindelijke zoekbeslissing. De grens tussen deze twee uitkomsten is belangrijk bij het onderzoeken van zoekgedrag.

De [inspectieservice](../../src/service_app.py) leest lokale bestanden bij het starten. In `real` controleert de objectroute het object-ID tegen de lokale publicatie-enveloppen. Zoeken en uitleg vertrouwen op de afgeleide zoekrecords. Op basiscommit `69a0ae1e` zijn beide bestanden `real_current_*.jsonl` leeg. Een lege uitkomst zegt dus niets over het actuele aanbod van de [Product API](../../src/product_api_v1.py). Die gebruikt in `real` de canonieke publicatiebron en past toegangsrechten toe. De synthetische modus gebruikt aparte testgegevens.

## Welke functies overlappen?

| Inspectieroute | Mogelijke opvolger en ontbrekende functie |
| --- | --- |
| `GET /` | De lokale browser combineert status, documenten, zoeken en uitleg. De Product API biedt deze bediening niet. |
| `GET /health` | `/v1/health` controleert een ander proces en geeft geen uitsluitsel over de inspecteur op poort 8000. |
| `GET /system/status` | `audit-current` toetst bestandsintegriteit. De inspecteur toont ook goedkeuring, risicotellingen, publicatiepoort en indexsignatuur. |
| `GET /sources` | De inspecteur leest manifest en bronregister. De CLI-opdrachten voor registratie en koppeling schrijven gegevens en vervangen deze leesfunctie niet. |
| `GET /documents` | `/v1/documents` beperkt het aanbod tot toegankelijke publicaties. Lokale tellingen omvatten ook ongepubliceerde objecten. |
| `GET /releases` | `/v1/updates` geeft wijzigingen binnen de rechten van de afnemer. De inspecteur groepeert lokale releases of synthetische gegevens. |
| `GET /knowledge/{object_id}` | `/v1/knowledge/{object_id}` levert een geautoriseerd productantwoord. De inspecteur geeft de lokale envelop of een gemarkeerd synthetisch voorbeeld met interne voorvertoning. |
| `POST /search` | `/v1/retrieve` ondersteunt zoeken met filters en limieten per afnemer. Lokale zoekrecords, resultaten en toegangsmodel verschillen. |
| `POST /retrieval/explain` | De losse [zoekprogramma’s](../../src/retrieval/) bieden deelresultaten. De inspecteur combineert lexicale en vectorresultaten, drempels, hybride rangschikking en bewijstoets voor dezelfde vraag. |

Houd de interne uitleg buiten de Product API. De [producttests](../../tests/test_product_api_v1.py) controleren dat ook een geldige afnemer de uitlegroutes niet kan aanroepen. De [inspectietests](../../tests/test_service_api_v1.py) bewaken beide modi en het verschil tussen kandidaten en de zoekbeslissing.

## Afnemers en bewijsgrenzen

- De browser roept zelf status, documenten, zoeken en uitleg aan. De [imagecontrole](../../tests/check_service_image.sh) gebruikt status en uitleg. Twee steekproeven uit [13 december](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49092811016/job/151014064116) en [16 december 2026](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49776765684/job/153349284355) tonen elk twee geslaagde controles in `real`. Dit zijn vier CI-aanroepen.
- Op 16 december zijn de 15 zichtbare GitHub-repositories van de eigenaar doorzocht op onder meer `/retrieval/explain`, `127.0.0.1:8000`, `VVN_SERVICE_MODE` en `vvn-data-service serve`. Buiten Metis-DS is geen directe aanroep gevonden. Een [herbouwplan](https://github.com/WilliamGomes41/Metis/blob/e4768fc6618de423570ac68a91d1bc9c99ec9c46/docs/plan/Metis-herbouwplan.md) noemt de toepassing. Linear leverde geen bevestigde afnemers op.
- Er waren geen toegangslogboeken van lokale installaties of verklaringen van beheerders beschikbaar. Het aantal menselijke sessies is onbekend. Dynamische aanroepen en niet-zichtbare repositories vallen buiten de zoekopdracht.

## Wanneer opnieuw beoordelen?

Beoordeel uitfasering opnieuw zodra de afnemers bekend zijn en voor elke benodigde functie een geteste opvolger beschikbaar is. Vereis een expliciet uitfaseringsbesluit en bevestigde migratie van de afnemers. Houd toegang, publicatiegrenzen en regressiedekking in stand. Deze stap wijzigt geen uitvoerbare code of gegevens. Een revert van deze deelwijziging herstelt de vorige documentatie en testset.
