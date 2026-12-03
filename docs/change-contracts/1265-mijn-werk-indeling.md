# Mijn werk: taken vooraan en compacte overzichtsbalk

Change class: C  
Rewrite risk: none  
Touches lifecycle invariants: no

Issue: #1265 (MET-184). Vervolg op #1245, #1246 en #1247.

## Belofte

Na aanmelding zijn de persoonlijke taken en de overzichten op ‘Mijn werk’ direct vindbaar, op desktop en mobiel.

## Wijziging

- De persoonlijke taken (`data-my-work-actions`) staan vooraan, in een werkvlak dat de beschikbare breedte gebruikt.
- De links naar Documenten, Kennisobjecten in review en Gepubliceerde kennisobjecten, met hun actuele aantallen, staan in een compacte balk (`<nav aria-label="Overzichten">`) onder de taken. De pijlicoontjes in die links zijn weg.
- Zonder taken toont de pagina "Er zijn geen taken die jouw aandacht vragen."
- Op kleine schermen staan de onderdelen onder elkaar (`assets/brand/my-work.css`).

## Wat gelijk blijft

Taakselectie, autorisatie, routes, de aantallen en de automatische verversing (`_MY_WORK_REFRESH`) veranderen niet. De verversing zoekt dezelfde `data-my-work-*`-markeringen op. Er is geen impact op protocol, schema, infrastructuur of afhankelijkheden.

## Bewijs

`tests/test_console_duty_first_home.py` (PostgreSQL) controleert dat de melding zonder taken zichtbaar is en dat de taken vóór de overzichtsbalk staan. De bestaande tests voor Mijn werk, stylesheetcaching en publicatietaken blijven slagen.
