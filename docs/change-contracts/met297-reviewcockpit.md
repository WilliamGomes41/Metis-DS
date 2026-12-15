# MET-297 · Gedrag van de reviewcockpit

Class C. Rewrite risk: none. Alleen testcode en meting. De CI-controle op
implementatietekst en alle productieroutes blijven ongewijzigd.

## Herhaalbare selectie

Voer dezelfde versie van het script vanuit de repository uit, ook bij het
meten van eerdere commits. Laat `--list` weg voor alleen de tabel per bestand.

```sh
python scripts/measure_html_tests.py --ref 1ef02240c8eedf0cd1531eb2a949561a17ccfcf5 --list
python scripts/measure_html_tests.py --ref e8c02b0e --list
python scripts/measure_html_tests.py --list
python scripts/check_test_sources.py --base origin/main
```

De telling gebruikt de Python-AST van `tests/**/test_*.py`. De sleutel is
bestand, eventuele klasse en testfunctie. Parameters en herhaalde controles
tellen per categorie één keer. Per assert geldt deze volgorde.

1. **Implementation** omvat de regels die de bestaande broncodescanner
   herkent, inclusief structurele contracten in tests. De CI rapporteert ook
   losse asserts en helpers. Die aantallen zijn niet onderling uitwisselbaar.
2. **Markup** signaleert letterlijke tags of tekstueel vastgelegde attributen
   inclusief de aanhalingstekens, ook in regexen. XPath-attributen met `@`
   vallen hierbuiten. Een label kan functioneel verplicht zijn terwijl de
   precieze schrijfwijze van het attribuut fragiel is.
3. **Content** omvat onder meer tekstvergelijkingen met `in` of `not in`
   op HTML-achtige namen of `.text`, tekstopvragingen en opvragen van rollen
   of toegankelijke namen. Een functie met beide soorten HTML-asserts telt
   in beide kolommen en één keer in **Uniek HTML**.

Dit is een selectie voor handmatige beoordeling. Een response kan bijvoorbeeld
JSON bevatten en controles in helpers of JavaScript kunnen buiten beeld vallen.
De eerdere schattingen van 444 of 448 zijn met deze definitie niet gereproduceerd.
De groepering per testmodule benadert een route. Voor de grootste groep is
handmatig vastgesteld dat alle elf gemarkeerde tests de reviewcockpit van
`/review` betreffen. Andere modules kunnen dezelfde URL testen.

| Scope | Markup | Content | Implementation | Uniek HTML |
| --- | ---: | ---: | ---: | ---: |
| 1ef02240 | 320 | 437 | 52 | 548 |
| e8c02b0e | 320 | 437 | 50 | 548 |
| Na wijziging | 309 | 438 | 50 | 546 |
| Reviewcockpit voor | 11 | 11 | 1 | 14 |
| Reviewcockpit na | 0 | 12 | 1 | 12 |

## Gedragsbewijs

```sh
(
  set -e
  unset METIS_TEST_POSTGRES_DSN
  export METIS_TEST_POSTGRES_STATE_FILE="$(mktemp)"
  METIS_TEST_POSTGRES_DSN="$(bash scripts/test_postgres.sh)"
  export METIS_TEST_POSTGRES_DSN
  trap 'bash scripts/test_postgres.sh --stop "$METIS_TEST_POSTGRES_STATE_FILE"' EXIT
  python -m pytest -q tests/test_measure_html_tests.py tests/test_v230_phase3_review_cockpit.py
)
```

De test gebruikt de serverrespons op een echte reviewaanvraag. Een anonieme
bezoeker krijgt 401, een onderzoeker zonder reviewrol 403 en de reviewer 200.
De tests controleren onder meer de gemarkeerde bronpassage, vraagteksten,
labels bij verplichte keuzen, de geblokkeerde goedkeuring, de afwijzing met
toelichting en het volgende object na opslaan. Voor de primaire tekst worden
verborgen en ingeklapte delen weggefilterd. Controles op verboden formuliervelden
gebruiken de hele boom, omdat verborgen velden meegestuurd kunnen worden.

De proef `test_review_action_contract_survives_formatting_but_requires_rejection`
wijzigt attribuutvolgorde, knopklassen en witruimte en leest het resultaat
opnieuw in. Dezelfde toets moet slagen. Bij verbergen van de afwijsactie moet diezelfde toets falen.
Vervolgens wordt de zichtbare afwijsknop een
gewone knop die het formulier niet meer verstuurt. Dezelfde toets moet nu
falen. Dit bewijst het servercontract. Het meet geen CSS-layout of JavaScript
in een browser.
