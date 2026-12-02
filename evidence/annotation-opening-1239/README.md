# Vorming naar de eerste correcte tekstselectie

De tijd loopt vanaf een klik op de echte link **Annoteren** in Vorming tot Chromium met het toetsenbord het afgesproken bereik heeft geselecteerd en de rol **Uitspraak** kan kiezen. De proef controleert blok-ID, begin- en eindpositie in Unicode-codepunten en SHA-256 van de geselecteerde tekst. Het laden van het documentoverzicht vóór de klik valt buiten de tijd.

## Bron en meetcondities

De doelbron is synthetische HTML met 16 secties, 512 alinea’s en drie bestaande uitspraakannotaties, waaronder een annotatie in de laatste alinea. De gemeten gebruiker is aangewezen reviewer. Voor iedere bibliotheek bevat een bewaarde PostgreSQL-dump dezelfde bewerkbare doelbron plus **1 of 27 reeds gevormde documenten**. Het voorbereide doeldocument telt in deze aantallen apart mee als bewerkbaar document. Beide revisies herstellen dezelfde dump en bronbestanden. De proef controleert in PostgreSQL hoeveel documentversies deze reviewer mag zien en hoeveel daarvan daadwerkelijk uit een uitspraak gebouwde KO’s bevatten.

Per combinatie van bibliotheek, browsercache en achtergrondwerk zijn 40 openingen voorzien. Bij een koude browsercache wordt de HTTP-cache van Chromium na het openen van Vorming en vóór de klik gewist. Warme metingen gebruiken dezelfde aangemelde browsercontext. Elke opening krijgt een nieuwe tab. De app en database zijn warm tijdens de tijdreeks. Een afzonderlijke eerste opening legt vast hoeveel tijd het upgraden van een op 1.1.645 voorbereide bron bij de nieuwe lezer vraagt.

Bij overlap klikt een tweede aangemelde gebruiker in een eigen tab op **Bron openen voor annotatie** voor een andere bron van 3.200 alinea’s. De echte worker voert de voorbereiding op dezelfde applicatie en PostgreSQL-instantie uit. De proef start de gemeten klik bij het begin van de fysieke extractie en kruist de klikperiode met de onafhankelijke start- en eindtijd van de voorbereiding. Elke meegetelde opening moet aantoonbaar overlappen. De lezende reviewer krijgt geen toegang tot deze werkbronnen. De lokale proeven gebruiken geen externe modeldienst.

Een nieuwe selectie kan onmiddellijk automatisch worden opgeslagen. In de tijdreeks wordt alleen de daaropvolgende `POST /annotations/api` in de testserver tegengehouden. Zo vergelijkt elke klik dezelfde documentgeneratie en annotaties. Alle bronlezingen, automatische voorstelverzoeken, workeroperaties, bediening en browsercache volgen de normale productroute. Een afzonderlijke controle gebruikt de echte schrijver, kiest de rol en leest het opgeslagen bereik uit PostgreSQL. Bij een reeds gebouwd KO volgt een tweede controle de bestaande Review-link **Aanpassen in de kaart**, toetst de exacte laatste passage en registreert een expliciete correctie op datzelfde KO. Oorspronkelijke bronlezingen worden apart geteld en gekoppeld aan het verzoek dat ze uitvoerde.

## Reproduceren

Gebruik geïnstalleerde Metis-testafhankelijkheden, Node, Playwright, Chromium, PostgreSQL-clientgereedschap en een afzonderlijke PostgreSQL-testinstantie met rechten om tijdelijke databases te maken. De runner gebruikt de normale `scripts/test_postgres.sh`-ingang. De synthetische accounts en hun tijdelijke aanmeldgegevens blijven in een lokale testmap. De PostgreSQL-dumps en ruwe serverlogs blijven daar eveneens.

Voer vanuit de checkout van de te toetsen wijziging de volgende opdracht uit. Vervang de drie paden door de lokale checkout van `38412f799fa381eb79e35090878638b77e7fa16c`, de kandidaatcheckout en een nieuwe privémappenlocatie buiten beide checkouts. Met `METIS_BROWSER_EXECUTABLE` kan het geïnstalleerde Chromium-binaire bestand worden aangewezen. `METIS_PLAYWRIGHT_MODULE` kan naar een bestaande Playwright-installatie verwijzen.

```sh
python evidence/annotation-opening-1239/run.py /pad/naar/release-645 /pad/naar/kandidaat /tmp/metis-klikmeting
```

De runner bouwt twee eenmalige uitgangssituaties, herstelt per proef een schone database en schrijft individuele metingen als JSONL. `--label before` en `--label after` kunnen afzonderlijk dezelfde privémappenlocatie gebruiken. `--samples 1` is een functionele rookproef. De acceptatiereeks gebruikt 40 herhalingen per conditie. De gerapporteerde p95 is de 38e gesorteerde waarde bij 40 metingen. De grens voor de klik is maximaal 1.000 ms mediaan en 2.000 ms p95 per conditie.

De SQL-aantallen en bytes beschrijven het GET-verzoek naar de editor, via de bijbehorende request-ID. Vooral de absolute wachttijd hangt af van hardware en belasting. De productie-export van de melder kwam van een andere bron. Productieacceptatie vereist metingen van de gebruikershandeling op de uitgerolde versie.
