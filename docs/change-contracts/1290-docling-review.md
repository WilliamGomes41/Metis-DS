# #1290 · Goedkeuren met Docling-bronbewijs

**Change class: B. Rewrite risk: none.**

Een bevoegde reviewer kan een actuele aanbeveling met een gebonden Docling-sterkteaanduiding goedkeuren. In productie stopte `POST /review` bij het ophalen van de extractieregistratie tijdens de I/O-vrije voorbereiding, met vingerafdruk `2f3778a775e0`.

De bestaande PostgreSQL-bronreader verifieert en laadt het Docling-bewijs in de leesfase van het voorbereide reviewcommando. Alleen de bronweergave van dat verzoek bewaart de registratie. De reviewkernel valideert dezelfde bronbinding. De bestaande commit hercontroleert revisie, bronidentiteit en bevoegdheid en bewaart de beoordeling en audit gezamenlijk. Een ontbrekend of afwijkend bewijs blokkeert een beoordeling die het nodig heeft. Er is geen wijziging in schema, bronidentiteit, correctie, retry of publicatievoorwaarden.

De regressieproef gebruikt een gegenereerde PDF en een gesimuleerde Docling-uitvoer. De echte vertaler, PostgreSQL-opslag en `POST /review` tonen dat het akkoord na herstart bij de juiste objectversie en canonieke hash hoort.
