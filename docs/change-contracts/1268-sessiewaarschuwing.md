# Sessiewaarschuwing onder de hoofdnavigatie

- Change class: B
- Rewrite risk: none
- Touches lifecycle invariants: no

## Belofte

Vanaf twee minuten resterende sessietijd staat onder de hoofdnavigatie een strook met links een rode klok, daarnaast de melding en rechts de bestaande actie. Op smalle schermen krijgt de knop zo nodig een tweede regel. Raad blijft rechtsonder.

## Besluiten (GO projectlead, datum)

De projectlead gaf op 4 december 2026 opdracht om het ontwerp uit [GitHub #1268](https://github.com/WilliamGomes41/Metis-DS/issues/1268) te implementeren. Het issue kreeg het label `ready-for-agent` en is gekoppeld aan MET-186.

## Bewijs

Chromium toetst op de ingelogde startpagina de grens van 120 seconden, het aftellen, de drie meldingen, de breedte en plaats van de strook en de positie van Raad. Het browserbewijs bevat de strook op desktop en mobiel. De bestaande sessietests toetsen de routes voor verlengen en opnieuw aanmelden.
