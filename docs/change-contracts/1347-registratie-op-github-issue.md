# Overdracht op basis van de registratie bij de GitHub-opdracht

Change class: B
Rewrite risk: none
Promise: Een door een repositorybeheerder geregistreerd GitHub-issue en MET-werkpakket worden als hetzelfde paar gebruikt in de PR-controle en in de bestaande Linear-projectie. Een administratieve correctie laat de betrokken PR op dezelfde commit opnieuw beoordelen.
Proof: Gerichte gedragstests voor registratie, bevoegdheid, duplicaten, wijziging en intrekking, oude koppelingen, exacte head en selectie van de korte Actions-run. Reproductie met de echte metadata van PR #1345 en GitHub-issue #1337.
Touches lifecycle invariants: no

GitHub beheert de koppeling. De worker schrijft het bestaande type Linear-comment. De actuele GitHub-rechten en labelgebeurtenissen bepalen wie mag registreren. De PR-job heeft leesrechten. Het aanvragen van een hercontrole gebeurt op de vertrouwde hoofdbranch. Bij ontbrekende gegevens of tegenstrijdige registraties faalt de betreffende controle. Een verouderde head, een opdracht die inmiddels gesloten is of het opnieuw starten van dezelfde run levert geen tweede productcommit op.

Een administratieve wijziging en de publicatie van een nieuwe Actions-uitslag zijn afzonderlijke gebeurtenissen. Een reeds zichtbare status kan daardoor kort de eerdere toestand weergeven. De werkelijke koppeling tijdens een Linear-schrijfactie wordt vooraf teruggelezen. Voor installatie en herstel volgt de beheerder het bedieningsprotocol. [GitHub–Linear-bewaking](../agents/linear-github-sync.md#nieuwe-koppeling-en-overdracht)
