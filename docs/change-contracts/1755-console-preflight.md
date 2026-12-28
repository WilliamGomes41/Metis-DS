# MET-434 · Procesherstel en selectieoverzicht vóór de push

Change class: C
Promise: Bij wijzigingen aan de consoleopstart worden de herstelproef en de selectieoverzichtproef vóór de push uitgevoerd, met controle op de juiste gereedheid en foutfase.
Proof: Reproduceer vertraagde antwoorden op dezelfde bron, controleer herstel en echte time-outs afzonderlijk en toets de lokale selectie op de wijziging van #1754.
Touches lifecycle invariants: no
Rewrite risk: none

[Linear](https://linear.app/metis-phoenix/issue/MET-434) · [GitHub #1755](https://github.com/WilliamGomes41/Metis-DS/issues/1755) · [Toetslijst](1755-agent-proof.json)

## Waar de controle ontbrak

Op [#1754](https://github.com/WilliamGomes41/Metis-DS/pull/1754) (`4ff905f9` ten opzichte van `6fbbbca2`) selecteerde `python scripts/check_move_tests.py --base origin/main --list` alleen `tests/test_console_auth_startup.py`. De gewijzigde test en documentatie verwijzen niet rechtstreeks naar de twee falende proeven. De [lokale selectie](../../scripts/check_move_tests.py) voegt bij wijzigingen aan de consoleopstart de herstartproef en precies één browsergeval toe. AC4 controleert ook dat een geselecteerd bestand of een gekoppelde toets geen dubbel werk oplevert en dat een losse andere wijziging geen extra browser start.

## Tegenproeven

- [Procesherstel](https://github.com/WilliamGomes41/Metis-DS/actions/runs/52264669956/job/161628070250) gaf bij een geldige herhaling `pre_review_llm_inactivity_timeout`. Een lokaal antwoord met 550 ms extra vertraging reproduceerde dit op beide revisies. [AC1](../../tests/test_bounded_processing_lifecycle.py) laat de lokale server nu 600 ms wachten en controleert na herstart de opgeslagen volgorde `interrupted` en `succeeded`. Succesvolle herstelpogingen gebruiken het bestaande budget van 5 s inactiviteit en 10 s totaal. AC2 behoudt de korte grens van 400 ms bij echte stilstand en weigert een te vroege herhaling.
- [Selectieoverzicht](https://github.com/WilliamGomes41/Metis-DS/actions/runs/52264669865/job/161626690022) overschreed in CI de proceslimiet van 90 s. De log identificeert de exacte stap niet. Met 700 ms extra vertraging op de kaartvalidatie faalde de oude proef lokaal op beide revisies. Een vroege klik kan het gewone formulier versturen, de kaart-ID verliezen en het volgende kaartverzoek laten uitblijven. [AC3](../../tests/browser_annotation_document_check.cjs) wacht bij interactieve handelingen op de actieve editor en controleert de kaart-ID na de dekkingsactie. De opslag in een ander tabblad en de terugweg met geblokkeerde kaartvalidatie blijven onderdeel van de proef. Ontbreekt het kaartverzoek bij herladen, dan faalt die stap na 10 s.

De lokale grens van vijf minuten, de volledige CI, productcode en productie-instellingen blijven gelijk. De vertragingen tonen kwetsbaarheden in de proeven. De belasting op de CI-runner is niet gemeten.
