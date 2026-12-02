# Mijn werk en de actuele documenttelling

Change class: B  
Rewrite risk: none  
Touches lifecycle invariants: no

## Belofte

Na aanmelding opent Mijn werk. Het Metis-logo brengt de gebruiker terug naar de startpagina. De tegel Documenten toont het actuele aantal unieke documenten in dezelfde catalogus als Documenten. Een expliciete bestemming in de Microsoft-aanmeldlink blijft leidend.

## Besluiten

Besluit projectlead, 2 december 2026. De catalogus blijft gemeenschappelijk voor iedereen die Documenten kan openen. De telling volgt die catalogus. Bron- en reviewrechten gelden per gebruiker op de bijbehorende werkplek. [Uitvoeringsissue #1245](https://github.com/WilliamGomes41/Metis-DS/issues/1245)

## Compositie

```mermaid
flowchart LR
  Browser["Mijn werk"] --> Page["GET /"]
  Browser --> Refresh["GET /mijn-werk/status"]
  Page --> Session["Bestaande sessiecontrole"]
  Refresh --> Session
  Page --> Count["Unieke documentidentiteiten tellen"]
  Refresh --> Count
  Count --> Cards["Bestaande PostgreSQL-documentkaarten"]
  Documents["GET /tree"] --> Cards
```

De huidige catalogus komt uit `list_document_cards` via `family_tree`. Mijn werk leest dezelfde compacte kaarten vóór zoekfilter en paginering. De telling groepeert op `logical_document_id`. Migratie 008 vult oudere documentlijnen via hun bestaande opvolgingsrelatie. De kolom is verplicht in PostgreSQL.

De eerste paginaopvraag vernieuwt een geldige Microsoft-sessie als navigatie. De verversingsroute controleert de sessie zonder de duur te verlengen. De browser vraagt de telling elke 15 seconden op zolang het tabblad zichtbaar is en bij terugkeer naar het tabblad. Een lege catalogus geeft nul. Een leesstoring toont een tijdelijke melding. Bij sessieverlies verwijdert de browser het getal uit beeld en biedt opnieuw aanmelden aan.

## Bewijs

De PostgreSQL-proeven volgen aanmelding, catalogus, opvolgende bronversies, persoonsgebonden bronrechten, leesfouten en sessieverval. Chromium voert de doorklik en terugkeer via het logo op 390 en 1440 pixels uit en toetst verversing na een bronregistratie in een tweede browsersessie.
