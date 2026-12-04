# Vraagt jouw aandacht per werkplek

- Change class: B
- Rewrite risk: none
- Touches lifecycle invariants: no

## Belofte

Op Mijn werk staan de titel, de dashboardtegels en de kaart Vraagt jouw aandacht onder elkaar. Per werkplek toont de kaart het aantal taken en in eerste instantie alleen de eerste taak. Zie meer toont de overige taken en wordt daarna Toon minder. Een automatische verversing behoudt de open- of dichtstand en de bestaande volgorde per werkplek.

## Besluiten (GO projectlead, datum)

De projectlead gaf op 4 december 2026 opdracht om het ontwerp uit [GitHub #1270](https://github.com/WilliamGomes41/Metis-DS/issues/1270) te implementeren. Het issue kreeg het label `ready-for-agent` en is gekoppeld aan MET-187.

## Bewijs

Chromium toetst de volgorde en uitlijning van titel, tegels en kaart, de paarse actielinks, de ingeklapte en geopende lijst en een wijziging in de taken tijdens de bestaande automatische verversing. De PostgreSQL-tests toetsen de bestaande taakselectie, roltoegang en links.
