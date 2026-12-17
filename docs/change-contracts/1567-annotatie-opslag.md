# Een mislukte conceptopslag blijft herkenbaar

MET-321 · #1567

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no

## Keuze

Een medewerker kan na een verbindingsfout nog tekst aanwijzen. De server kan de eerste selectie al hebben opgeslagen. De editor overschreef de uitleg bij een volgende bewerking en de automatische controle meldde alleen nog dat de opslagfout moest worden opgelost. Dat maakte de benodigde actie onduidelijk.

De bestaande conceptopslag blijft de enige schrijver. Bij een onzeker antwoord blijft de foutmelding staan en wacht de editor op de bestaande knop ‘Opslaan opnieuw proberen’. De editor bewaart de nieuwe selectie in het geheugen. Eerst herhaalt hij het oorspronkelijke commando ongewijzigd. Het bestaande idempotente opslagcontract geeft de eerdere uitkomst terug. Daarna volgt de nieuwe selectie met een eigen commando op de bevestigde revisie. Bij een expliciete invoerafwijzing blijft correctie mogelijk. Opslag en controle gebruiken dezelfde statusregel, zodat de controle de opslagfout niet vervangt. De editor belooft geen lokaal herstel van onbevestigd werk na sluiten.

## Optionele telling

Bij een HTTP-fout of verbindingsfout voor de aantallen geaccepteerde en afgewezen voorstellen meldt de browser één vaste waarschuwing `annotation_application_answer_delivery_failed` per mislukte verzending. Dit signaal werkt onafhankelijk van het afleverpunt. Het bevat geen documentgegevens, aantallen of foutinhoud en wordt niet duurzaam opgeslagen. De telling kan verloren gaan. Automatische herhaling kan dubbel tellen en is daarom uitgesloten. Deze telling bepaalt geen annotatietoestand en vervangt geen auditbewijs. De medewerker houdt de status van de feitelijke opslag.

## Bewijs en bereik

De Chromium-proef in `browser_guided_annotation_check.cjs` gebruikt een synthetisch document en PostgreSQL. Een afgebroken aanvraag en een 422 schrijven niets. Na serveracceptatie laat de proef alleen het antwoord wegvallen. Nieuwe bronwoorden blijven zichtbaar op 390 en 1440 pixels. Na opnieuw proberen zijn precies twee wijzigingen opgeslagen. De voorstellenproef in `browser_card_application_check.cjs` simuleert een 503 en een verbroken verbinding en controleert het onafhankelijke signaal en de opgeslagen kaart.

De CI-proef `test_annotation_error_handlers.py` staat geen lege catch-blokken of inline lege Promise-catches toe bij de telling, conceptopslag, herhaling en controle. Een synthetische lege handler moet de grens overschrijden. De tekstscan herkent de gebruikte JavaScript-vormen, geen willekeurige indirecte callbacks of semantisch lege functies. Andere editorpaden en algemene Python-handlers vallen buiten deze stap.
