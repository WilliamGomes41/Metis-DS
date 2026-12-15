# MET-273 · wachttijd tot de verplichte checks groen zijn

## Besluit op 15 december 2026

De drie onafhankelijke controles starten tegelijk. De tien testgroepen wachten op
alle drie. Chromium wacht op wijzigingscontract en architectuur, zoals de
karakteriseringsproeven. Bij een mislukte preflight kan Chromium dus al draaien.
De eindcontrole vereist nog altijd vier successen, inclusief preflight.
Bij normale runs verwerkt die job alleen rapporten. GitHub slaat daar de
PostgreSQL-service over via een lege image. De historische A08- en D6a-proeven
houden de service, net als de tien groepen, Chromium en karakterisering.
De triggers, actuele basis, importbewaking, testselectie en drie verplichte
statussen blijven gelijk.

## Vóór deze correctie

De laatste tien gemergde PR’s op basis d1b55842, 14 en 15 december.
GitHub-activiteit op de branch tot de laatste groene status op dezelfde SHA
(handoff-contract en beide teststatussen). Tijden in seconden, behalve de
som van CI-jobtijden in minuten, zonder facturatieafronding. P is push tot
start preflight / uitvoering. B is tijd na preflight tot browserstart /
pip / proef. G is de laatst afgeronde groep met dezelfde uitsplitsing.
DB is containerinitialisatie in de eindcontrole.

| PR en run | SHA | totaal | P | B | G | DB | minuten | tests |
|---|---|---:|---|---|---|---:|---:|---:|
| [#1514](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49379769323) | 38c7a222 | 1060 | 88/39 | 18/28/650 | (8) · 217/25/588 | 26 | 114.7 | 9499 |
| [#1515](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49387348107) | bffd5a59 | 816 | 32/41 | 4/20/544 | (7) · 4/25/629 | 23 | 114.0 | 9501 |
| [#1516](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49393080980) | b10ba327 | 855 | 32/49 | 3/23/637 | (0) · 3/22/550 | 21 | 116.7 | 9501 |
| [#1517](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49408402369) | 53b78de8 | 828 | 30/42 | 3/18/523 | (6) · 3/24/625 | 23 | 116.2 | 9501 |
| [#1518](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49413933120) | cab38806 | 850 | 36/44 | 4/25/625 | (5) · 3/24/560 | 21 | 109.2 | 9501 |
| [#1519](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49417825186) | ab3ab6d1 | 1068 | 120/50 | 143/19/510 | (4) · 224/22/555 | 22 | 106.5 | 9504 |
| [#1521](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49421376938) | e5506065 | 1109 | 43/49 | 231/26/640 | (2) · 294/22/536 | 23 | 103.0 | 9522 |
| [#1522](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49425701261) | 38a4c46e | 986 | 91/45 | 178/19/516 | (4) · 187/24/552 | 21 | 105.0 | 9526 |
| [#1523](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49429631567) | 588ba68f | 946 | 81/48 | 7/26/627 | (6) · 109/22/580 | 22 | 112.6 | 9528 |
| [#1524](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49504946483) | 1e363375 | 821 | 43/49 | 3/18/507 | (0) · 3/26/594 | 23 | 111.7 | 9541 |

Alle tien hebben 73 skips en vier verwachte fouten, nul PostgreSQL-skips
(PostgreSQL 16) en 49 geslaagde browserproeven. Geen annuleringen, herstarts
of updates vanaf main in deze reeks. Twee eerdere rode commits afzonderlijk:

- [#1517 fa44778f](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49403664202) eindigde na 891 s, 110,7 runnerminuten. De correctie volgde 1.471 s na de eerste push. Totaal tot groen 2.299 s.
- [#1524 3c21f9e4](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49495717948) eindigde na 813 s, 102,1 runnerminuten. De correctie volgde 3.288 s na de eerste push. Totaal tot groen 4.109 s.

Mediaan 15:00,5, p90 17:48 (negende waarde), circa 110,5 runnerminuten
mediaan per definitieve commit. Vijf laatste groepen wachtten 109–294 s
na preflight, de rest 3–4 s. Bij #1521 wachtte ook Chromium 231 s.
De runnercapaciteit is onzeker. Eerder aanbieden van onafhankelijk werk
kan de wachttijd verkorten. De overbodige database kostte 21–26 s per run.
Bij de eerdere [#1460](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49034035712/attempts/1)
faalde de grens van 600 ms voor review tijdens extractie. Na 149 s wachttijd
draaiden [groep 6 en afhankelijke jobs opnieuw](https://github.com/WilliamGomes41/Metis-DS/actions/runs/49034035712/attempts/2).
De tweede poging op dezelfde SHA slaagde. De oorzaak van de overschrijding
is onbekend. Behoud de grens en gerichte herstart.

## Acceptatie

Vergelijk tien opeenvolgende vergelijkbare PR’s met de
[nulmeting](https://github.com/WilliamGomes41/Metis-DS/issues/1457#issuecomment-7658927614)
en [eerste nameting](https://github.com/WilliamGomes41/Metis-DS/issues/1457#issuecomment-7671163618).
Doel maximaal 14:40,5 mediaan en 18:28 p90. Meet ook de tijd vóór preflight
en wachttijd vanaf de laatste eigen afhankelijkheid per job. Vergelijk
testidentiteiten, skips, browser- en PostgreSQL-bewijs en neem alle pogingen mee.
Een verwachte besparing telt niet als nameting.
