# MET-349 · Geselecteerde kennisobjecten

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no
Promise: De annotator ziet alle gekozen kaarten, kan ze per type lezen en bouwt de actuele selectie één keer.
Proof: [Test per criterium](1638-agent-proof.json) · [proeven](../../tests/test_guideline_selection_overview.py) · [registratie #1638](https://github.com/WilliamGomes41/Metis-DS/issues/1638)

## Dezelfde proefrichtlijn in Chromium

Op [main a3a7f55c](1638/before349.png) koos ik ‘Ik ben klaar met dit document’, ‘Opgeslagen annotaties’ en ‘Afronden en bouwen’. In [de nieuwe route](1638/after349.png) koos ik dezelfde eerste knop, klapte ik de kaart open en koos ik ‘Ga door met bouwen’. Beide routes vroegen drie klikken en twee paginaovergangen inclusief de inzage. De nieuwe inzage toont de volledige kaart. Tijdwinst is niet gemeten.

Beide routes gebruiken de bestaande ronde en één POST naar /annotations/finalize. Er volgde geen herhaalde controle via /annotations/check of source_work=true. De nieuwe route leest voor deze proef eenmaal /annotations/saved-cards. De aparte lijst met signalen en de oude bediening voor Documentcontrole vervallen voor richtlijnen. Andere profielen behouden de bestaande bediening. De editor, revisiecontrole, objectbinding en bouwfunctie blijven de bestaande grenzen voor wijzigingen.

## Verwachting en waarneming met synthetische gegevens

| Proef | Verwacht | Waargenomen |
| --- | --- | --- |
| AC1 | Volledige bronvolgorde | [43 kaarten](1638/selection-1440.png) over twee laadpagina’s, inclusief twee fragmenten in één lange uitspraak. [Smalle weergave](1638/selection-390.png) |
| AC2 | Onafhankelijk lezen | Twee kaarten open met muis en toetsenbord. Na sluiten bleef één open. Geen netwerkverzoek. |
| AC3 | Alleen gekoppelde velden | Drie typen vergeleken. A en B delen de voorwaarde, C mist die. Alleen B toont de uitzondering. |
| AC4 | B in de bestaande editor | [Terug bij de rij](1638/return.png) na opslaan. Zonder wijziging bleef de revisie gelijk. |
| AC5 | Alleen B terugnemen | Na herladen 42 van 43 over. Gedeelde tekst en historie bleven behouden. Lege selectie blokkeert bouwen. |
| AC6 | Rechten en binding respecteren | Gebonden kaart beschermd met uitleg. Rechtstreekse verzoeken zonder schrijfrechten geweigerd. |
| AC7 | Oude invoer weigeren | Tweede sessie behield de nieuwere revisie. Oude acties geweigerd met herstel naar de actuele selectie. |
| AC8 | Bron hervatten of één keer bouwen | Terugkeer zonder bouw. Bij herhaling één bouwopdracht met alle 41 kaarten in de bouwproef. |
| AC9 | Dekking binnen annoteren | Bij volledige dekking leidde herstel naar de sectie. Daarna rechtstreeks bouwen. Selectiedekking vereiste geen sectiebevestiging. |
| AC10 | Historie en andere routes behouden | Oude fase, historische kaart, herbouw, terugkeer uit Review en artikelroute gecontroleerd. |
| AC11 | Eén groep per aanwezig type | [Opgeslagen annotaties](1638/saved.png) en overzicht tellen ook de volgende pagina mee. Bronvolgorde hersteld na terugschakelen. |
| AC12 | Wisselen zonder verlies | Open details en invoer bleven staan. Na opslaan stond de kaart [in de nieuwe groep](1638/changed.png). Terugnemen werkte in beide tellingen door. |

## Overdracht van het testbewijs

De [CI-run op 10f19baf](https://github.com/WilliamGomes41/Metis-DS/actions/runs/50682870920) bevestigde de twaalf proeven. Toch kon de agentcontrole de overdracht niet vaststellen. De push en de latere aanpassing van de PR-beschrijving startten elk een geslaagde overdrachtscontrole voor dezelfde commit ([eerste run](https://github.com/WilliamGomes41/Metis-DS/actions/runs/50682870884), [tweede run](https://github.com/WilliamGomes41/Metis-DS/actions/runs/50682897766)). De controle op main verlangt precies één resultaat per naam.

Werk voor deze PR de verwijzing naar de geteste toetslijst bij vóór het pushen van de bijbehorende commit. Controleer daarna dat GitHub één geslaagde `handoff-contract` en één geslaagde `test` voor die commit meldt. Leg de onafhankelijke tegenproef en het besluit elk vast als nieuwe reactie.
