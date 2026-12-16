# Prestatiemetingen

Kies de meting die bij je vraag past. De Pythonbestanden in deze map bevatten de meetlogica. De bestaande commando’s in [scripts](../) lezen de opties en schrijven de resultaten als JSON. Start de voorbeelden vanuit de hoofdmap met de [ontwikkelomgeving](../../docs/STACK_SETUP_BASELINE.md) actief.

| Vraag | Meetlogica | Opdracht |
| --- | --- | --- |
| Hoeveel gegevens leest de console tijdens het navigeren? | [Navigatie](console_navigation.py) | `python scripts/benchmark_console_navigation.py` |
| Wat kost de voorbereiding van langere bronteksten? | [Bronverwerking](review_source_scaling.py) | `python scripts/benchmark_review_source_scaling.py --sizes 150 600` |
| Hoe lang duurt de opbouw van de console? | [Opstarten](console_startup.py) | `python scripts/benchmark_console_startup.py --repeats 3` |
| Welke databaseopzet maakt een commit zichtbaar voor een tweede verbinding? | [Database-isolatie](database_isolation.py) | `python scripts/benchmark_test_database.py --repeats 3` |
| Wat verandert er als consoletests een transactie terugdraaien? | [Testopstelling](console_fixture.py) | `python scripts/benchmark_console_fixture.py --ref HEAD --output output/runtime/fixture.json` |

De eerste twee opdrachten gebruiken synthetische gegevens. Gebruik voor de laatste drie een [tijdelijke PostgreSQL 16-testdatabase](../../docs/agents/postgres-tests.md) en stel `METIS_TEST_POSTGRES_DSN` in. De laatste opdracht voert twee testrondes uit in een tijdelijke Git-werkmap. Het opgegeven uitvoerpad is relatief aan je huidige werkmap.

Vanuit een andere werkmap kun je het absolute pad naar het commando gebruiken. Met `--help` zie je de beschikbare opties per meting.
