# Proza openen en annotaties opslaan

Lokale meting voor #1219, #1223 en #1224 op 30 november 2026. De nulmeting gebruikt `f64909a4`. De opslagwijziging staat in `b1200223` en de definitieve prozaroute in `e50cd926`.

## Gekozen annotatie openen

Twee lokale ASGI-servers draaiden tegen dezelfde PostgreSQL 17.11-testdatabase, bronversie, gekozen annotatie en controleronde. De kleine HTML-richtlijn had twee koppen, een begeleidende passage en een opgeslagen uitspraak. Beide versies gebruikten Chromium en de bestaande scriptcache.

Elke herhaling begon in een nieuwe browsercontext met een aangemelde onderzoeker. De eerste navigatie opende de kaart met koude cache. De tweede opende dezelfde URL in dezelfde context. De volgorde van de twee servers wisselde per herhaling. Het eindpunt was een ingeschakelde editor met de gekozen uitspraak zichtbaar in de annotatiekaart. Onderstaande tijden lopen vanaf navigatiestart. Andere regressietests draaiden op dezelfde machine.

| Browsercache | Vooraf, mediaan (min–max) | Nadien, mediaan (min–max) | Aantal per versie |
|---|---:|---:|---:|
| Koud | 370 ms (309–487) | 325 ms (251–387) | 7 |
| Warm | 246 ms (219–337) | 209 ms (162–303) | 7 |

## Werk per HTTP-verzoek

De ASGI-proef gebruikte de kleine bron uit `browser_annotation_document_check_fixture`, de aangemelde onderzoeker en zeven GET-verzoeken per handeling. De aantallen queries en DB-JSON-bytes komen uit `metis.console.performance`. De inspectieteller telt aanroepen van het volledige bouwoverzicht. Voor- en nameting gebruikten dezelfde fixture-inhoud in afzonderlijke testdatabases. De nameting op `f455e4aa` gebruikte dezelfde serverside implementatie als `e50cd926`.

| Route | Volledige inspecties voor → na | SQL-queries voor → na | DB-JSON-bytes voor → na | GET mediaan voor → na |
|---|---:|---:|---:|---:|
| Proza, annotatiefase | 0 → 0 | 23 → 23 | 7.408 → 7.408 | 54 → 64 ms |
| Proza, controleronde geopend | 1 → 0 | 49 → 23 | 19.302 → 7.408 | 91 → 67 ms |
| Rechtstreeks naar Documentcontrole | 1 → 1 | 49 → 32 | 19.302 → 8.394 | 83 → 83 ms |

## Opslaan tijdens een tweede verzoek

De ASGI-proef vertraagde de synchrone opslagopdracht kunstmatig met 200 ms en liet die een bekend schrijfconflict teruggeven. Een onafhankelijk leesverzoek stond vanaf 10 ms na de start van de POST ingepland. Dat leesverzoek was na 214 ms voltooid op de nulversie en na 35 ms met de threadpool, gemeten vanaf de start van de POST. De POST gaf beide keren HTTP 409. Dit is één gecontroleerde gelijktijdigheidsproef.

De regressietest `test_another_request_completes_while_annotation_save_waits` toetst de volgorde met twee events. Hij laat de echte opslag pas verdergaan nadat de andere GET is afgerond. `test_open_document_check_sees_build_that_finishes_during_inspection` toetst de bouwstatus tijdens het laden. De Chromium-proef `browser_annotation_document_check.cjs` bewaart de actieve kaart wanneer een tweede tab de annotatie wijzigt.
