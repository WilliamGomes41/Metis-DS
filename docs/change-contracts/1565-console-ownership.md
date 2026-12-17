# MET-319 · Eigenaarschap van consoletoegang

Change class: B
Rewrite risk: none

De preflight van een PR voert via `git show` het script
`scripts/check_console_ownership.py` uit de basiscommit uit. De uitbreiding
geldt daardoor vanaf de volgende PR na integratie. De bestaande toets op de
volgorde van methoden blijft gelden. Er verandert geen productgedrag.

## Inventaris en handhaving

Op `610b5f86` geven alle Python-bestanden onder `src/` met `ast.walk`:

- 416 attributen met een naam die met een underscore begint op de letterlijke
  naam `console`, inclusief leesverwijzingen.
- 221 aanroepen van attributen met de naam `_connect`, waarvan 96 op iets
  anders dan de letterlijke naam `self`. Dit omvat geldige transactiedeelnemers.

De nieuwe regel gebruikt geen van beide totalen als plafond. Per relatief
bestandspad, gekwalificeerde klasse/functie, grens en volledige AST van de
opdracht of aanroep telt de controle voorkomens. Een positief verschil met
dezelfde scan op de uitgepakte basis blokkeert de PR. Ontvanger, argumenten
en SQL-tekst tellen mee, regelnummers en Python-inspringing niet. SQL en
waarden verschijnen niet in de melding. Op deze basis blijven na de
uitzonderingen twee mutaties en dertien SQL-aanroepen over. Ook legitieme
bestaande aanroepen buiten de vaste eigenaars vallen onder deze vergelijking.
Wijziging daarvan vereist verplaatsing naar de eigenaar of voorafgaande
afzonderlijk beoordeelde aanpassing van de regel.

## Grenzen

- `_bindings` hoort bij de console-initialisatie, de lokale ReviewChangeSet en
  de gerichte synchronisatie van Review en documenten. Alleen `self` in de
  expliciete methoden in `BINDING_OWNERS` is vrijgesteld. De toets herkent
  toekenningen, verwijderingen, subscriptdoelen en de vermelde mutatormethoden.
  De twee bestaande verwijderpaden gebruiken nog rechtstreeks `pop`.
- `workflow.annotation_sets` wordt aangemaakt en gewijzigd door de annotatie-
  opdrachten `pin_source`, `save` en `finalize`. Alleen de genoemde lezers in
  `ANNOTATION_READERS` mogen daarnaast enkelvoudige SELECT-statements toevoegen,
  inclusief validatie bij herstel. De controle herkent de gekwalificeerde
  tabel in het eerste argument of het benoemde argument `query` van execute
  en executemany bij letterlijke SQL.
- De workflowtransactie beheert de verbinding. Een deelnemer kan via
  `workflow_store_connection` een actieve verbinding lenen. Een verbinding
  openen of doorgeven aan bijvoorbeeld `read_heads` geeft geen eigen SQL-recht
  en is op zichzelf toegestaan.

## Beperkingen en bewijs

Geen gegevensstroomanalyse voor aliassen van de map, dynamische attributen,
helpers, gewijzigde waarden achter dezelfde naam of verplaatsingen binnen
dezelfde functie met identieke AST. Geen SQL-parser voor variabelen,
samengestelde SQL, ongekwalificeerde namen of andere tabellen. Tabelnamen
in SQL-commentaar en gelijknamige attributen kunnen ook een signaal geven.
De toets bewijst geen correcte transactiegrenzen tijdens uitvoering.

`tests/test_console_ownership.py` voert de echte workflowstap in tijdelijke
Git-repositories uit met een uitgeschakelde kandidaatcontrole. Proeven toetsen
ook uitruil binnen één functie, dubbeltellingen, geldige deelnemers,
opslag en herstel. Lokaal herhalen met
`python scripts/check_console_ownership.py --base origin/main` en
`python -m pytest -q tests/test_console_ownership.py`.
