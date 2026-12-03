# Eén document openen in Mijn reviewwerk

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no
Promise: een directe documentlink toont uitsluitend het toegewezen document met zijn actuele vervolgactie en een terugweg naar het persoonlijke overzicht.
Proof: een PostgreSQL-proef controleert de aangevraagde documentidentiteit bij de status- en kaartlezers in beide leesstanden. Chromium volgt de teruglink met het toetsenbord en controleert de resterende reviewtaak na een beoordeling.

## Besluit en leesroute

De projectlead gaf op 1 december 2026 opdracht om het Review-voorstel via de GitHub-afspraken uit te voeren. [Werkpakket #1231](https://github.com/WilliamGomes41/Metis-DS/issues/1231)

Het persoonlijke werkbord selecteert eerst de metadata voor de ingelogde reviewer. Op het overzicht bepaalt paginering welke maximaal 25 kaarten status, reviewplicht en deelnamehistorie nodig hebben. Bij een directe documentlink is de selectie één snapshot. De query en de kaartlezers gebruiken die selectie; de statusmiddleware laat de statusberekening aan die lezers over. Zo blijft de volledige trajectenlijst apart bereikbaar. Zoeken, thema en pagina blijven beschikbaar bij terugkeer vanuit het gekozen document.

De bestaande document- en reviewstores onderhouden de kaartinvoer bij schrijven. De compacte lezer toont een ontbrekende of verouderde voorbereiding als onbekend. Bevoegdheid, beslisregels en bronverificatie bij een passage of reviewbesluit blijven bij hun huidige eigenaar. De wijziging introduceert geen migratie of nieuwe schrijver.

## Gecontroleerde ingebruikname

1. De releaseoperator legt vóór een wissel de actieve release en de huidige waarde van `CONSOLE_REVIEW_CARD_READS` vast. Een ontbrekende instelling gebruikt `legacy`.
2. Controleer het schema voor compacte kaarten en voer de bestaande alleen-lezen controle `python scripts/prepare_review_cards.py --all --check` uit. Vereist een document voorbereiding, volg de bestaande voorbereidings- en verificatiestappen van het kaartcontract. Vergelijk met dezelfde reviewer en documentversies de open aantallen, de eerste/tweede beoordeling en de vervolglink in beide standen. Neem ook wachtend en afgerond werk mee.
3. Na geslaagde controles en releasegoedkeuring wordt `compact` de actieve leesstand voor productie. De vorige instelling is het terugvalpunt. Volg het deploymentprotocol voor de configuratiewijziging en verificatie.
4. Meet vóór en na met dezelfde rol, browser, documenten en omvang van het werkbord. Begin bij de klik op Review, of afzonderlijk bij de klik op een documentlink; stop zodra de eerste verwachte reviewactie zichtbaar is en op invoer reageert. Rapporteer aantallen, mediaan en p95 per ingang, met koude en warme navigatie apart. Vergelijk ook fouten, onbekende kaartgegevens en de gekozen vervolgactie.

[Kaartvoorbereiding en terugval](../architecture/review-cards-905.md) · [Deploymentprotocol](../agents/deployment-protocol.md)
