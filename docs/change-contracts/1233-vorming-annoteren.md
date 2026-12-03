# Van Vorming naar Annoteren

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no
Promise: bij bronvoorbereiding opent de volgende bevoegde stap zodra de browser gereedheid vaststelt. Bij heropenen hergebruikt de editor de al weergegeven tekst van ongemarkeerde passages.
Proof: Chromium houdt de echte extractor tegen, observeert een statusantwoord zonder paginanavigatie en volgt na vrijgave de bestaande bevestiging tot de bedienbare editor. De heropenproef telt opnieuw aangemaakte tekstknopen voor de ongemarkeerde testpassage.

## Leesroute en herstel

De bron-openopdracht reserveert de bestaande voorbereiding. Een zichtbaar wachtscherm vraagt alleen de status van het gekozen document op. PostgreSQL leest de huidige toewijzing, de aanwezigheid van de vastgelegde bron en de laatste poging tot menselijke bronvoorbereiding voor die snapshot. De gewone annotatiepagina bepaalt na de gereedmelding welke bevestiging of editor de gebruiker mag openen. Tijdens het wachten houdt de statusaanvraag de sessie niet actief. Bij een onderbroken verbinding blijft de pagina bruikbaar en probeert zij het opnieuw. Een verborgen tabblad plant geen nieuwe aanvragen. Zonder JavaScript werkt de bestaande periodieke paginaverversing. Na een fout blijft opnieuw proberen een expliciete gebruikershandeling.

De browser gebruikt bij heropenen de tekstknoop die de server voor een ongemarkeerde passage heeft geleverd. Gewijzigde tekst en passages met selecties blijven de bestaande markeerroute volgen. De wijziging vraagt geen datamigratie. Terugzetten van de applicatieversie herstelt het vorige verversgedrag.

## Verificatie

De lokale vergelijking gebruikt één synthetische HTML-bron en een bestuurbare extractor. Meet van de klik tot het voortgangsscherm, vervolgens van het vrijgeven van de extractor tot de zichtbare inhoudsopgave. Meet heropenen apart tot de editor invoer accepteert. De lokale looptijden geven geen productiepercentielen of conversietijd van grote PDF's. De PostgreSQL-proeven omvatten beide ondersteunde opslagstanden, de actuele toegang, de beperkte runtimebevoegdheden, een gestopte poging en de bestaande expliciete herstart.

## Acceptatie op de PDF-openroute

Start vanuit Vorming met tien nieuw ontvangen versies van dezelfde synthetische PDF van twintig pagina’s. Noteer afzonderlijk de eerste zichtbare reactie, het terugkeren van de transactie die de bron voor annotatie vastlegt, het verschijnen van de inhoudsopgave en de eerste bedienbare passage na directe bevestiging. De voorgestelde lokale grens is een mediaan van maximaal één seconde tussen vastlegging en zichtbare inhoudsopgave. Heropen elk document en controleer tekstselectie en het aantal nieuwe extracties en bouwopdrachten.

Herhaal de heropening van een vaste kaart bij één en 27 gevormde documenten. Onderbreek tijdens voorbereiding één statusverzoek en controleer automatisch herstel. Trek in een bestaande sessie de annotatierol in en controleer zowel de statusroute als de rechtstreekse werkplek. Voor de productiecontrole koppelt de releaseoperator de gemelde klik aan de actieve release en extractor en vergelijkt diezelfde meetmomenten vóór en na uitrol. [Implementatievoorstel](https://github.com/WilliamGomes41/Metis-DS/issues/1219#issuecomment-7318873218)
