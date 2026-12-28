# MET-432 · Historische pilotimport behouden

Change class: C
Promise: De historische pilotopdracht blijft beschikbaar zolang extern gebruik onbekend is. De inventaris maakt onderscheid tussen testgebruik, beheer en actuele publicatie.
Proof: Controleer de geregistreerde aanroepers, de opdracht als module en bestand, de JSONL-lezer en de scheiding van uitvoer bij gelijktijdige taken met eigen paden.
Touches lifecycle invariants: no
Rewrite risk: none

[Linear](https://linear.app/metis-phoenix/issue/MET-432) · [Registratie #1757](https://github.com/WilliamGomes41/Metis-DS/issues/1757) · [Eerder onderzoek #1217](https://github.com/WilliamGomes41/Metis-DS/issues/1217) · [Toetslijst](1757-agent-proof.json)

## Besluit van de projectleider op 28 december 2026

William Gomes bevestigde dat extern gebruik onbekend is. Behoud `python -m src.storage_prepare` en `python src/storage_prepare.py` totdat beheer dit heeft gecontroleerd. De classificatie `ACTIVE-OPERATOR` in de [levenscyclusinventaris](../../config/code_lifecycle_inventory.v1.json) beschrijft de beschikbaarheid van de opdracht. Er is geen externe gebruiker of taak bevestigd.

**Vervolg voor OPENVRAAG-S3.** De pilotbeheerder controleert de taakplanners, importtaken en handmatige procedures op beide ingangen en de combinatie van `--approved-out` en `--report-out`. Leg bij [#1217](https://github.com/WilliamGomes41/Metis-DS/issues/1217) per gecontroleerde omgeving de datum, eigenaar en uitkomst vast, ook wanneer er geen taak is gevonden. William beslist daarna afzonderlijk over eventuele uitfasering. De [verwijderlijst](../plans/verwijderlijst-na-annotatie-en-reviewkaart.md) houdt beide ingangen tot dat besluit beschikbaar.

## Wat de inventarisatie aantoont

Op [8b669e6b](https://github.com/WilliamGomes41/Metis-DS/tree/8b669e6ba815e90f3ad98f08301f078106b588d9) is gezocht met `git grep -nE 'storage_prepare|storage-prepare|--approved-out|OPENVRAAG-S3'`. De resultaten zijn vergeleken met [de eerdere beoordeling](https://github.com/WilliamGomes41/Metis-DS/pull/1220).

| Bron | Bevinding |
| --- | --- |
| Applicatie, verpakte CLI, beheerscripts, workflows en deployment | Geen aanroep van de pilotopdracht gevonden. De vermelding in [releasecontrole](../../scripts/release_control_preflight.py) selecteert opslagcontroles bij een wijziging van het bestand. |
| [JSONL-tests](../../tests/test_jsonl_readers.py) | Sinds [#1472](https://github.com/WilliamGomes41/Metis-DS/pull/1472) importeert de test de module en gebruikt hij `read_jsonl`. De oorspronkelijke aanduiding zonder testaanroepers is achterhaald. |
| Bedieningsinstructies | [Het historische stappenplan](../history/STEP5_PREP_README.md) noemt de import. De geraadpleegde instructies tonen geen actuele uitvoering aan. |

Bij de lokale proef levert een goedgekeurd object met beoordelaar, datum en beide identificatoren één uitvoerregel op. Een goedgekeurd object zonder beoordelaar wordt geweigerd. De [CLI-tests](../../tests/test_operator_cli_contracts.py) toetsen ook dat twee gelijktijdige taken met **eigen uitvoerpaden** hun rapporten apart houden en bij louter afwijzingen oude uitvoer leegmaken. Gelijktijdig schrijven naar hetzelfde bestand valt buiten deze proef.

Alleen de modulebeschrijving verandert in `src`. De historische selectie geeft geen toestemming voor publicatie. De actuele publicatiecontrole en de opslagmigratie blijven ongewijzigd.
