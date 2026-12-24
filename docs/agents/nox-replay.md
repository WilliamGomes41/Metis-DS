# MET-385 · Lokale ketenproef voor William

**Advies aan William** — Behoud de afzonderlijke controles. De proef laat zien waar fouten worden gevonden. Voor een besluit over het schrappen van een uitvoering ontbreekt een vergelijkbare meting van gemiste fouten en doorlooptijd.

## Herhalen

Draai vanuit een schone checkout met de testafhankelijkheden van Metis `python -m pytest -q tests/test_factory_nox_replay.py`. De proef maakt lokale Git-klonen van HEAD met uitsluitend bestandsverkeer. De tijdelijke opdracht gebruikt de twee Python-proeven uit MET-381 met fictieve criteria en een lokaal gemaakte toetslijst. Een commentaarwijziging in dat testbestand zorgt dat de verplaatsingscontrole het hele bestand selecteert.

Git, pytest, de tegenproef, de voorbereiding en teruglezing via `agent_proof`, de repositoryhook en de beslislogica van `agent_control` draaien echt. De fixture simuleert Linear, de GitHub-registratie, de PR, de groene CI-jobs, de review en het persoonlijke besluit. De hook ontvangt een lokale ref via standaardinvoer. Er is geen echte push, wijziging van rechten of besluit van William.

## Lokale resultaten

| Invoer | Eerste controle die de fout vindt | Uitkomst |
| --- | --- | --- |
| Doel A opgehaald terwijl B gekozen is | Tegenproef op doelidentiteit | De juiste variant slaagt. De gewijzigde variant faalt op de bedoelde bewering. |
| Alleen HTTP-status gecontroleerd | Tegenproef op de zwakke test | De test mist één fout. Beide varianten slagen. De negatieve review houdt het besluit tegen. |
| Verplichte test overgeslagen | JUnit-controle tijdens prepare | Geen bevestiging in de trackerfixture en geen lokaal pushbewijs. |
| Criterium na prepare veranderd | Herlezing van de opdracht bij PR-controle | De vastgelegde toetslijst wijkt af. De lokale hook leest Linear zelf niet opnieuw. |
| Basis, werkboom of commit afzonderlijk veranderd | Snapshot voor basis en werkboom, refcontrole voor de commit | Alle drie geweigerd vóór de testselectie. |
| GO voor een oudere commit | PR-besluit op de nieuwe revisie | Blijft in afwachting, ook met een actuele positieve review. |

In de geldige proef draaien vier tests in de verplaatsingscontrole en twee in de acceptatieselectie. Dat zijn zes uitvoeringen van vier unieke gevallen, dus twee herhalingen binnen de hook. De twee uitvoeringen tijdens prepare, interne pytest-processen van de tegenproef en gesimuleerde CI vallen buiten deze telling. De meetopzet bevat één bewust gemiste doelverwisseling in de zwakke test. De tegenproef vindt die alsnog. Het aantal gemiste fouten in productgebruik is onbekend.

## Historische referentie

De [vaste selectie](../../tests/nox_pilot/review_runs.csv) bevat de unieke SHA’s uit de eerste regel van REVIEW-reacties op de acht oneven PR’s van #1661 tot en met #1675. Per SHA staat de GitHub Actions-run van de job `test` met de overige mislukte jobs van dezelfde run. De bron is te controleren op `https://github.com/WilliamGomes41/Metis-DS/actions/runs/<run>`.

Van 19 reviewcommits hadden er 13 een groene en 6 een rode CI-run. De 26 rode jobs horen bij zes unieke run-ID’s over vijf PR’s. #1667 had twee rode runs en #1661, #1663, #1669 en #1675 elk één. Een verzameljob levert geen extra run op. De selectie zegt niets over commits zonder review of over de reden voor een vervolgcommit.

## Praktijk en besluit

De geautoriseerde push van MET-384 op `d3901b94` liet vier herhalingen bij acht uitvoeringen zien. De verplaatsingscontrole duurde 3,490 s en de gekoppelde tests 3,286 s. Dit is alleen een observatie van de lokale hook. De eerste afzonderlijk geautoriseerde volledige praktijkproef van MET-385 staat nog open. Registreer daarbij de eerste foutdetectie, ontsnapte fouten, aantoonbare herstelcommits en herhalingen per fase op dezelfde selectie. De tijdwinst en de verandering in foutkans blijven onbekend.

| Beslissing | Advies en terugval |
| --- | --- |
| Toetslijst en importcontrole eerder uitvoeren | Behoud de vroege diagnose en de hercontrole op de definitieve revisie. Bij afwijking de toetslijst opnieuw maken en prepare herhalen. |
| Doelidentiteit en browsergedrag toetsen | Behoud de inhoudelijke tegenproef en de afzonderlijke browserproef. Bij ontbrekend browserbewijs de vereiste browserjob opnieuw draaien. De lokale proef meet geen browsergedrag. |
| Dubbele pytest-uitvoering vereenvoudigen | Behoud beide selecties en de onafhankelijke CI. Schakel bij onvergelijkbare rapporten de optionele meting uit en voer alle proeven opnieuw uit. |
| Bevestiging en besluit samenvoegen | Houd teruglezing, hook, onafhankelijke review en Williams GO gescheiden. Na een revisiewijziging opnieuw toetsen en een nieuw besluit afwachten. |
