# MET-386 · Wat levert de beoordeelde aanbeveling al mee?

De lokale proef volgt één synthetische HTML-richtlijn, bronversie 1.0, van de annotatiekaart tot de actieve publicatie en twee API-antwoorden. De aanbeveling en alle zes gekoppelde passages blijven leesbaar. De API geeft minder informatie over hun functie en vindplaats dan de gepubliceerde bronbinding bevat.

| Passage | Annotatie, review en publicatie | Zoektekst en beide API-antwoorden |
| --- | --- | --- |
| Aanbeveling | Kernpassage in alinea 1 | Volledige uitspraak |
| Doelgroep | K01 in alinea 2 | Tekst bij doelgroep, afzonderlijk veld `target_group` leeg |
| Voorwaarde | K04 in alinea 3 | Tekst bij voorwaarde, `applies_if` in het zoekresultaat leeg |
| Uitzondering | K05 in alinea 4 | Tekst bij uitzondering, `except_if` in het zoekresultaat leeg |
| Rationale | K08 in alinea 5 | Verklaart de uitspraak |
| Overwegingen | K09 in alinea 6 | Verklaart de uitspraak |
| Wetenschappelijke onderbouwing | K10 in alinea 7 | Onderbouwt de uitspraak |

De interne zoekprojectie bewaart in `metadata.source_bound_context` per passage de taak, de relatie met het kennisobject, het tekstbereik en de bronverwijzing. Bij het maken van de zoektekst krijgen K08 en K09 voor het eerst hetzelfde label. K10 blijft herkenbaar. Beide API-routes geven de bronversie en dezelfde projectiehash terug. Voor deze aanbeveling toont `/v1/retrieve` alleen de vindplaats van de kernpassage. Bij `/v1/knowledge/{id}` ontbreekt ook die vindplaats.

## Eerst de bestaande koppeling controleren

De gekoppelde reden is direct beschikbaar. De extra reden in alinea 8 is wel aanwezig in de richtlijn en is nooit aan de kaart gekoppeld. De proef houdt een afzonderlijke conceptbron buiten de actieve vrijgave. Zoeken op de conceptpassage leidt tot onthouding.

De tegenproeven verwijderen in kopieën een uitzondering, een bronbinding, een regel zoektekst of een regel uit het API-antwoord. De vergelijking wijst telkens de eerste afwijking aan. Bij verlies onderweg is de eerder beoordeelde passage de eerste plek om te kijken. Deze proef geeft geen toestemming om andere tekst op te halen of aan het advies toe te voegen.

## Reproduceren

Voer `python -m pytest -q tests/test_ko_source_baseline.py` uit met de lokale PostgreSQL-testomgeving. De proef gebruikt gescheiden accounts voor annotatie, review en publicatie, een tijdelijke bronopslag en de lokale product-API. De uitkomsten gelden voor deze synthetische aanbeveling. Andere objecttypen, PDF-vindplaatsen, intrekking en vervanging zijn hier niet onderzocht.
