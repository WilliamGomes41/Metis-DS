# MET-370 · Navigatie en meldingen in Review en Vorming

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no
Promise: Bij kleine opmaakwijzigingen behoudt de beoordelaar de toepasselijkheidsvraag, de juiste terugweg, de beheerlink en de melding na het opslaan van de beslisstructuur.
Proof: [Toetslijst](1646-agent-proof.json) · [gedragsproeven](../../tests/test_review_explicit_rendering.py) · [registratie #1646](https://github.com/WilliamGomes41/Metis-DS/issues/1646)

## Afbakening en bewijs

Het werkbord levert zoekterm, pagina en thema aan de renderers voor document en werklijst. De persoonlijke lijst en alle trajecten gebruiken dezelfde paginering met eigen filters. Het traject bepaalt de beheerlink op basis van bestaande rechten en publicatiestatus. De kaart levert de vraag aan het veld met de bestaande opties. Vorming geeft de bestaande terugkeervlag na opslag door aan de graafweergave. Rechten, beslissingen, brongegevens en opslag blijven gelijk.

Op de basisversie leidde een regeleinde na de openingsnaam van de navigatie in beide overzichten tot een fout. Een extra attribuut op de beheerlink of graafkop liet de knopstijl of de opslagmelding verdwijnen. Wijziging van de tekst van de algemene documentlink verhinderde terugkeer naar het gekozen document. Dezelfde tijdelijke wijzigingen lieten na de aanpassing beide overzichten openen en de drie functies intact.

De proef voor de handmatige graafeditor gebruikt een testdubbel voor de geslaagde schrijfactie en volgt de echte HTTP-omleiding. Voor de weigering gebruikt hij de bestaande opslagregels van een geannoteerde boom. Alleen de melding na terugkeer valt onder deze wijziging. De vlag in het adres is geen bewijs van een opgeslagen besluit.

## Weergave

In Chromium bij 390 en 1440 pixels zijn de lokaal gerenderde pagina’s en het kaartfragment met de bestaande console-CSS gecontroleerd. De keuzegroep behield vijf opties en de geselecteerde optie. De paginalinks van beide lijsten en de terug- en beheerlink hielden de verwachte bestemming en konden focus krijgen. De statusmelding stond alleen op de succesweergave. Bij geen van deze proeven was de pagina breder dan het venster.

Impeccable signaleerde in de negen volledige HTML-documenten telkens de bestaande kaartnesting en twee achtergrondeffecten van de console. De vormgeving blijft ongewijzigd.

## AC4 · Dezelfde vraag in kaart en melding

Beide reviewkaarten en de algemene melding bij een onverenigbaar besluit halen ‘Is dit toepasbaar?’ uit `review_task_copy_v1`. De standaardvraag van het losse keuzeveld blijft onafhankelijk. Als de gekozen combinatie bekend is, blijft de melding de keuze, het besluit en de toegestane alternatieven noemen.

Voor de correctie citeerde de algemene melding in de regressieproef nog ‘Is deze passage op zichzelf bruikbaar?’. Na de correctie slaagden alle vier de gekoppelde proeven. De proef laat de HTTP-foutafhandeling beide soorten conflicten tonen door de leesfunctie tijdelijk een fout te laten geven. In Chromium waren de twee keuzegroepen en beide meldingen zichtbaar op 390 en 1440 pixels zonder horizontale overloop. Impeccable wees ook op de bestaande krappe binnenruimte van een sectie op de compacte kaart. De opmaak is ongewijzigd.
