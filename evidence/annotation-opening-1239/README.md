# Vorming naar de eerste correcte tekstselectie

De tijd loopt vanaf een klik op de echte link **Annoteren** in Vorming tot Chromium met het toetsenbord het afgesproken bereik heeft geselecteerd en de rol **Uitspraak** kan kiezen. De proef controleert blok-ID, begin- en eindpositie in Unicode-codepunten en SHA-256 van de geselecteerde tekst. Het laden van het documentoverzicht vóór de klik valt buiten de tijd.

## Resultaat op de definitieve productcode

`78f8aa48cbc11ee7c60769374a70d154d6e5c6f1` laat Chromium de twee benodigde editormodules naast elkaar ophalen. Op deze versie haalden **8 van 8 condities** de afgesproken grens van 1.000 ms mediaan en 2.000 ms p95. Elke tabelcel geeft mediaan / p95 in milliseconden voor 40 echte klikken.

| Gevormde buurdocumenten | Browsercache | Tweede gebruiker | 1.1.645 | Eerste kandidaat | Definitieve kandidaat | Beide grenzen gehaald op definitieve kandidaat |
| ---: | --- | --- | ---: | ---: | ---: | --- |
| 1 | Leeg | Rust | 957 / 1.495 | 612 / 1.016 | 438 / 575 | Ja |
| 1 | Warm | Rust | 918 / 1.638 | 529 / 1.101 | 392,5 / 529 | Ja |
| 1 | Leeg | Bereidt bron voor | 1.257 / 1.540 | 919 / 1.358 | 925,5 / 1.155 | Ja |
| 1 | Warm | Bereidt bron voor | 1.194,5 / 1.491 | 792,5 / 1.223 | 843 / 1.041 | Ja |
| 27 | Leeg | Rust | 849,5 / 1.232 | 468 / 676 | 457,5 / 689 | Ja |
| 27 | Warm | Rust | 826 / 1.066 | 399 / 553 | 414,5 / 585 | Ja |
| 27 | Leeg | Bereidt bron voor | 1.391,5 / 2.268 | 1.059 / 1.430 | 919 / 1.282 | Ja |
| 27 | Warm | Bereidt bron voor | 1.470 / 2.562 | 907 / 1.250 | 844,5 / 1.074 | Ja |

De twee vergelijkingen bevatten één gezamenlijke set van 320 referentieklikken, 320 klikken op de eerste kandidaat en 320 op de definitieve kandidaat. Bij alle 960 klopten het blok, de Unicode-posities en de inhoudshash. Alle 480 klikken bij gelijktijdige voorbereiding vielen deels of geheel tijdens de fysieke extractie van de andere bron. Per bibliotheek en toestand bleven de generatie en de drie annotaties van het doeldocument gelijk, met nul nieuwe oorspronkelijke bronlezingen, extracties, verwerkingspogingen of bouwopdrachten. [Definitieve vergelijking met 640 individuele klikken](annoteren-klikken.csv)

Chromium registreerde bij alle 320 definitieve openingen precies één aanvraag per benodigde module. Bij alle 160 openingen met lege cache overlapten de twee downloads. Het verschil tussen de twee starttijden was 0 / 2 ms mediaan / p95. Bij iedere opening met lege cache droeg de server 101.023 bytes voor de twee modules over. Bij alle 160 warme openingen las Chromium beide uit de cache. De runner leest Resource Timing nadat de onafhankelijke klikstopwatch is gestopt.

### Werk aan de andere bron

De echte worker kreeg bij elke gemeten overlap één nieuwe bron met 3.200 alinea’s. De cijfers lopen van `processing_claimed` tot `processing_finished` en geven mediaan / p95 in milliseconden over 80 opdrachten per bibliotheek en revisie.

| Gevormde buurdocumenten | 1.1.645 | Eerste kandidaat | Definitieve kandidaat |
| ---: | ---: | ---: | ---: |
| 1 | 1.043 / 1.336 | 5.595 / 7.114 | 5.722,5 / 6.789 |
| 27 | 1.184,5 / 2.198 | 6.081,5 / 7.472 | 5.939 / 7.385 |

De aanleg van de geverifieerde blokken en navigatie verplaatst werk naar de eenmalige bronvoorbereiding. De lokale transportlogs telden nul externe modelstarts. De gemeten workerduur beschrijft lokale verwerkingstijd. Voor de kosten in productie zijn de daar geregistreerde modelaanroepen en het gebruik van de worker nodig.

### Bestaand KO en eerste opening

Op de definitieve code duurde het rechtstreeks heropenen van het al gebouwde KO vanuit Review 588 ms. De editor toonde 9 blokken en wees exact het opgeslagen blok, bereik en citaat aan. De teruggelezen kaart veroorzaakte nul annotatieschrijfacties, extracties, verwerkingspogingen of bouwopdrachten. Het Review-traject telde vóór de klik 3 oorspronkelijke bronlezingen en vanaf de klik 0. Daarna is op diezelfde kaart de bewust gekozen correctie **Onderbouwing** met de juiste bronposities en citaathash opgeslagen.

Op de apart herstelde 27-dump kostte de eerste klik op de definitieve code zonder beheeropdracht 2.305 ms. In een afzonderlijke herstelling duurde het vooraf aanleggen van de ontbrekende index 1.526,9 ms en de daaropvolgende eerste klik met lege browsercache 468 ms. Tijdens die klik telde de proef nul volledige bronreconstructies, oorspronkelijke bronlezingen, extracties of bouwopdrachten. Beide cijfers voor de eerste klik zijn individuele waarnemingen. De echte opslag van een uitspraak koppelde één productevent met `opening=prepared` aan hetzelfde commando. Daarin waren `selectable_ms` en `first_selection_ms` respectievelijk 193 en 285 ms. [Functionele waarnemingen definitieve productcode](annoteren-functioneel.json)

## Eerste kandidaat met begrensde bronlezing

De referentie is 1.1.645 op `38412f799fa381eb79e35090878638b77e7fa16c`. De eerste kandidaat op `78908a97d349a242005b7cb3370db26e654c2d6b` laat 24 van de 528 bronblokken in de eerste editorweergave zien. In de 320 referentieklikken las het editorverzoek steeds 710.896 bytes database-JSON met 23 SQL-opdrachten. De 320 kandidaatklikken gebruikten steeds 106.278 bytes met 17 SQL-opdrachten. De HTML kromp van 775.242 naar 60.717 bytes. Deze aantallen waren bij 1 en 27 gevormde buurdocumenten gelijk.

Deze kandidaat haalde beide snelheidsgrenzen in zeven van acht condities. Bij 27 gevormde documenten, lege browsercache en een gelijktijdige bronvoorbereiding bedroeg de mediaan 1.059 ms en de p95 1.430 ms. De referentie gaf daar 1.391,5 en 2.268 ms. Alle 640 oorspronkelijke individuele waarnemingen blijven bewaard. [Oorspronkelijke klikmetingen](annoteren-klikken-78908a97.csv)

Het vanuit Review heropende KO wees op beide revisies dezelfde annotatie, bronpositie en citaathash aan. De eerste kandidaat opende de kaart in 826 ms met 9 tekstblokken. De referentie deed daar 1.761 ms over met 528 tekstblokken. Per revisie is deze handeling één keer gemeten. Op beide revisies traden drie oorspronkelijke bronlezingen op tijdens de voorbereiding van het Reviewscherm, vóór de klik op **Aanpassen in de kaart**. Eén stond bij de landing na aanmelden en twee bij het openen van het documentdetail. Het heropenen en controleren van de kaart gaf nul nieuwe originele bronlezingen, annotatieschrijfacties, extracties of bouwopdrachten. Een afzonderlijke bewuste correctie met **Onderbouwing** op datzelfde KO werd duurzaam met de juiste bronposities en inhoudshash opgeslagen. [Functionele waarnemingen eerste kandidaat](annoteren-functioneel-78908a97.json)

## Bron en meetcondities

De doelbron is synthetische HTML met 16 secties, 512 alinea’s en drie bestaande uitspraakannotaties, waaronder een annotatie in de laatste alinea. De gemeten gebruiker is aangewezen reviewer. Voor iedere bibliotheek bevat een bewaarde PostgreSQL-dump dezelfde bewerkbare doelbron plus **1 of 27 reeds gevormde documenten**. De dumps bevatten respectievelijk 3 en 81 al gevormde KO’s op die buurdocumenten, vastgesteld uit de bewaarde `human_annotation`-koppelingen in `workflow.document_objects`. Het voorbereide doeldocument telt apart mee als bewerkbaar document. Deze vergelijking vergroot tegelijk het aantal documenten en KO’s. Ze meet de kosten van de editor voor deze twee bibliotheken. Een afzonderlijke groeicoëfficiënt per document of per KO vraagt onafhankelijke variatie van beide aantallen. Elke revisie herstelt dezelfde dump en bronbestanden. Bij de 1-documentreferentie en de eerste kandidaat kregen rust en overlap elk een eigen herstel van diezelfde dump. Iedere gestarte tijdreeks opent de editor eerst één keer buiten de steekproef. De proef controleert in PostgreSQL hoeveel documentversies deze reviewer mag zien en hoeveel daarvan daadwerkelijk uit een uitspraak gebouwde KO’s bevatten.

Voor en na draaiden PostgreSQL 17.11, de applicatie, de worker en Chromium 151.0.7922.173 met affiniteit voor CPU 0–3 op dezelfde Linux-machine. De langlopende regressiereeks was op CPU 4 geplaatst. Tijdens het slot van de eerste referentiemeting met 27 gevormde documenten draaiden ook enkele onafhankelijke test- en Chromiumprocessen op CPU 0–3. De gezamenlijke CPU-quota van de testomgeving bedroeg vier kernen. Rust betekent dat de tweede gebruiker geen bronvoorbereiding uitvoert.

Per combinatie van bibliotheek, browsercache en achtergrondwerk zijn 40 openingen voorzien. Bij een koude browsercache wordt de HTTP-cache van Chromium na het openen van Vorming en vóór de klik gewist. Warme metingen gebruiken dezelfde aangemelde browsercontext. Elke opening krijgt een nieuwe tab. De app en database zijn warm tijdens de tijdreeks. Een afzonderlijke eerste opening legt vast hoeveel tijd het upgraden van een op 1.1.645 voorbereide bron bij de nieuwe lezer vraagt.

Aan het eind van de 27-documentenreferentie had Chromium de 77e overlappende meting voltooid en vastgelegd toen het sluiten van het gebruikte testtabblad bleef wachten. Een tweede sluitopdracht aan datzelfde Chromium-tabblad gaf het vrij. De laatste drie gebruikersklikken verliepen op dezelfde browsercontext en database. De stopwatch was vóór het sluiten gestopt. De runner herhaalt zo nodig de sluitopdracht na de meting.

Bij overlap klikt een tweede aangemelde gebruiker in een eigen tab op **Bron openen voor annotatie** voor een andere bron van 3.200 alinea’s. De echte worker voert de voorbereiding op dezelfde applicatie en PostgreSQL-instantie uit. De proef start de gemeten klik bij het begin van de fysieke extractie en kruist de klikperiode met de onafhankelijke start- en eindtijd van de voorbereiding. Elke meegetelde opening moet aantoonbaar overlappen. De lezende reviewer krijgt geen toegang tot deze werkbronnen. De lokale proeven gebruiken geen externe modeldienst.

Een nieuwe selectie kan onmiddellijk automatisch worden opgeslagen. In de tijdreeks wordt alleen de daaropvolgende `POST /annotations/api` in de testserver tegengehouden. Zo vergelijkt elke klik dezelfde documentgeneratie en annotaties. Alle bronlezingen, automatische voorstelverzoeken, workeroperaties, bediening en browsercache volgen de normale productroute. Een afzonderlijke controle gebruikt de echte schrijver, kiest de rol en leest het opgeslagen bereik uit PostgreSQL. Bij een reeds gebouwd KO volgt een tweede controle de bestaande Review-link **Aanpassen in de kaart**, toetst de exacte laatste passage en registreert een expliciete correctie op datzelfde KO. Oorspronkelijke bronlezingen worden apart geteld en gekoppeld aan het verzoek dat ze uitvoerde.

## Reproduceren

Gebruik geïnstalleerde Metis-testafhankelijkheden, Node, Playwright, Chromium, PostgreSQL-clientgereedschap en een afzonderlijke PostgreSQL-testinstantie met rechten om tijdelijke databases te maken. De runner gebruikt de normale `scripts/test_postgres.sh`-ingang. De synthetische accounts en hun tijdelijke aanmeldgegevens blijven in een lokale testmap. De PostgreSQL-dumps en ruwe serverlogs blijven daar eveneens.

Voer vanuit de checkout van de te toetsen wijziging de volgende opdracht uit. Vervang de drie paden door de lokale checkout van `38412f799fa381eb79e35090878638b77e7fa16c`, de kandidaatcheckout en een nieuwe privémappenlocatie buiten beide checkouts. Met `METIS_BROWSER_EXECUTABLE` kan het geïnstalleerde Chromium-binaire bestand worden aangewezen. `METIS_PLAYWRIGHT_MODULE` kan naar een bestaande Playwright-installatie verwijzen.

```sh
python evidence/annotation-opening-1239/run.py /pad/naar/release-645 /pad/naar/kandidaat /tmp/metis-klikmeting
```

De runner bouwt twee eenmalige uitgangssituaties, herstelt per proef een schone database en schrijft individuele metingen als JSONL. `--label before` en `--label after` kunnen afzonderlijk dezelfde privémappenlocatie gebruiken. `--samples 1` is een functionele rookproef. De acceptatiereeks gebruikt 40 herhalingen per conditie. De gerapporteerde p95 is de 38e gesorteerde waarde bij 40 metingen. De grens voor de klik is maximaal 1.000 ms mediaan en 2.000 ms p95 per conditie.

De afzonderlijke echte opslag levert ook een `annotation_click_observed` met dezelfde command-ID. `selectable_ms` meet tot het activeren van de selectiebediening. `first_selection_ms` meet tot de eerste herkende selectie en bevat in productie de handelingstijd van de gebruiker. De onafhankelijke Chromium-stopwatch loopt tot het volledige afgesproken bereik en de beschikbare rol.

De eerste 80 referentieklikken in rust bij één buurdocument bevatten de volledige klikduur, tijd tot de eerste responsbyte (TTFB), servertijd, anker en byte- en queryaantallen. De drie extra tussentijden voor navigatie, editorbediening en bronfocus zijn bij die oudste reeks leeg. De modulekolommen bevatten waarden voor de definitieve kandidaat, waarvoor de runner ook Chromium Resource Timing vastlegde.

De SQL-aantallen en bytes beschrijven het GET-verzoek naar de editor, via de bijbehorende request-ID. Vooral de absolute wachttijd hangt af van hardware en belasting. De productie-export van de melder kwam van een andere bron. Productieacceptatie vereist metingen van de gebruikershandeling op de uitgerolde versie.

## Eerste klik na de voorbereiding van een bestaande bron

Op `1c4d2ddc9fd93b91ccf23b5230c2a85455608ea4` is de oorspronkelijke 1.1.645-database met 27 gevormde buurdocumenten opnieuw hersteld. De controle vond één ontbrekende index op de doelbron. De beheeropdracht legde die index in 1.768 ms aan. Een tweede uitvoering controleerde dezelfde bron en vond nul resterende indexen.

Daarna bedroeg de eerste gebruikersklik met lege browsercache **462 ms** tot de geverifieerde selectie met beschikbare rol. Het serververzoek duurde 73 ms en las 106.278 bytes database-JSON. Chromium toonde 24 van de 528 blokken. Tussen de beheeropdracht en het einde van de eerste selectie telde de proef vier aanroepen van de begrensde bloklezer en nul volledige reconstructies, oorspronkelijke bronlezingen, extracties, verwerkingspogingen of bouwopdrachten. Deze afzonderlijke proef telt één eerste klik. [Individuele meting](eerste-klik-na-voorbereiding.json)

Met dezelfde synthetische dumps en een checkout vanaf deze beheerwijziging voert de runner deze afzonderlijke proef als volgt uit.

```sh
python evidence/annotation-opening-1239/run.py /pad/naar/release-645 /pad/naar/kandidaat /tmp/metis-klikmeting --historical-first
```
