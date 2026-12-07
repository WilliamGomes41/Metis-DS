# Uitfasering van de losse bronrol-POST

## Besluit van de projectlead op 7 december 2026

William bevestigde dat geen externe client `POST /annotations/source-role` nodig heeft en gaf opdracht de ingang uit te faseren. Het annotatieformulier was al verwijderd. Een rechtstreeks of herhaald verzoek krijgt 404 of 405. Bestaande annotaties en bronbesluiten blijven op dezelfde bronversie leesbaar.

De vervallen opdracht bouwde een selectie voor één bereik of een voorgestelde groep. Ook de exclusieve groepscontrole en groepsvoorstellen kunnen vervallen. Het reguliere annotatiecommando, de leesbare historische selectie, Documentcontrole en de zelfstandige bronrolhandelingen in Review behouden hun contract. De database ondergaat geen migratie. De regressieproef gebruikt een synthetisch besluit dat de oude POST op `67bee48` daadwerkelijk heeft opgeslagen.
