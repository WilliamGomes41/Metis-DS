# MET-429 · Bronpositie per beslisboomfragment

Change class: B
Promise: Na verwerking en herlezing verwijst ieder beslisboomfragment naar zijn eigen tekstveld in de oorspronkelijke bytes, ook bij identieke teksten.
Proof: Controleer opgeslagen bronbereiken na annotatie, confronteer de extractie met escapes en ambigue invoer en vergelijk bestaande fragmenthashes.
Touches lifecycle invariants: no
Rewrite risk: none

[Linear](https://linear.app/metis-phoenix/issue/MET-429) · [GitHub #1749](https://github.com/WilliamGomes41/Metis-DS/issues/1749) · [Acceptatietests](1749-agent-proof.json)

## Oorzaak en bewijs

Op `771b4bc7` zocht de extractor vanaf een ID naar het volgende tekstveld, ook voorbij het einde van het object. Als dat mislukte koos hij de eerste gelijke tekst in het bestand. De fout was al zichtbaar vóór opslag. De PostgreSQL-proef doorliep ook ontvangst, annotatie, vorming en teruglezen. Het scorelijstkenmerk onderscheidt de tweede knoop van de eerste zonder de positie als identificatie te gebruiken.

Onderstaande startbytes komen uit dezelfde synthetische export met twee gelijke vragen. De test vergelijkt ook de eindbytes en regelnummers.

| Veldvolgorde | Knoop 1 vóór → na | Knoop 2 vóór → na |
| --- | --- | --- |
| Beide ID eerst | 191 → 191 | 288 → 288 |
| Alleen tweede tekst eerst | 191 → 191 | 191 → 262 |
| Beide tekst eerst | 262 → 165 | 165 → 262 |

## Bron en foutafhandeling

De bestaande JSON-decoder valideert de export. De locator volgt in de originele bytes de collectie, elementindex en het directe tekstveld. De positie omvat de aanhalingstekens en de oorspronkelijke escapes, met een exclusieve eindbyte. De gedecodeerde waarde moet overeenkomen met het tekstveld vóór normalisatie. De volgorde van fragmenten blijft paden, knopen, uitkomsten.

Een ontbrekende, lege of dubbelzinnige tekst stopt de extractie met `boom_locator_unresolved`. De annotatieroute vertaalt dit naar `invalid_boom_freeze`. Een geweigerde voorbereiding laat de objectrevisie intact en geeft geen gegokte koppeling aan Review door.

## Herlezing en bestaande revisies

De bronbytes, bronhash, fragmentnummering en hashformule veranderen niet. Op de bestaande controle-export blijven alle vier fragmenthashes gelijk. Een gecorrigeerde positie verandert wel de hash van dat fragment en kan daarmee ook het bewijs voor de extractie wijzigen. Bij herlezing gebruikt de annotatieroute dezelfde extractor. Een eerdere selectie of verzegeling mag bij een afwijking niet stilzwijgend aan nieuwe posities worden gekoppeld.

Voor een afzonderlijke controle van historische gegevens kan een bevoegde beheerder de oorspronkelijke bytes tegen de bronhash verifiëren en de extractie alleen-lezen herhalen met dezelfde document- en bron-ID. Vergelijk per collectie en elementindex de opgeslagen en herberekende positie en fragmenthash, vóór verdere splitsing. Rapporteer aantallen afwijkingen en onleesbare bronnen apart. Deze wijziging onderzoekt geen productiegegevens en herschrijft geen bestaande revisies.
