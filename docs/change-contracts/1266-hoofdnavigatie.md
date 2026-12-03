# Mijn werk in de hoofdnavigatie

- Change class: B
- Rewrite risk: none
- Touches lifecycle invariants: no

Issue: #1266 (MET-185).

## Belofte

Op brede schermen staat **Mijn werk** vóór **Inleveren** in de hoofdnavigatie. Op smalle schermen opent de knop **Menu** dezelfde lijst, met **Mijn werk** bovenaan. Op de startpagina gebruikt die link de bestaande markering voor de huidige pagina. Op brede schermen geeft de balk de naam rechts 33 px ruimte. De naam wordt nooit samengedrukt: past de balk met een breder systeemlettertype niet op één rij, dan breekt hij om naar een tweede rij. Vanaf 1680 px blijft de balk op één rij.

## Besluiten (GO projectlead, datum)

De projectlead gaf op 3 december 2026 in de implementatiesessie GO voor het ontwerp in [GitHub #1266](https://github.com/WilliamGomes41/Metis-DS/issues/1266). Het issue kreeg daarop het label `ready-for-agent`.

## Bewijs

De bestaande browsercontrole van de ingelogde console toetst de volgorde, de huidige link op Mijn werk en Inleveren, de markering en de ruimte naast een testnaam. Op 1360, 1440 en 1680 px toetst ze dat de naam op één regel staat. Op mobiel toetst de controle ook het openen en sluiten met het toetsenbord. De browserrun bewaart beelden van de startpagina op 1440 en 390 px, met op mobiel ook het geopende menu.
