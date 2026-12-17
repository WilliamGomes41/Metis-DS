# MET-320 · Auditbewijs van beslisboomcommando’s

Change class: A
Rewrite risk: none

```text
Lifecycle entity: WorkingRevision
Lifecycle transition: Save or confirm a decision graph with one durable receipt.
Initial durable state: Editable snapshot with named reviewer, prior graph and PostgreSQL ledger.
Trigger: update_decision_graph or confirm_decision_graph
Authorization: Existing named reviewer and role checks, rechecked under lock.
Validation: Source evidence, command identity, payload, revision, graph and prior reviews as before.
Mutable entities: Current working objects, bindings, graph and append-only audit evidence.
Immutable entities: Source, prior versions, existing receipts and releases.
Workflow state before: Editable review
Workflow state after: Editable review with recorded graph or confirmation
Release state before: No release on this revision
Release state after: Unchanged
Serving state before: Revision not served
Serving state after: Revision not served
Expected API result: Existing result with idempotent flag for exact retries.
Expected UI result: Existing graph result or error, no new screen.
Failure result: Missing or failed store stops command, no file, no partial commit.
Restart result: Receipt recoverable from PostgreSQL with the same command identity.
Recovery result: Existing transaction rollback and refresh on failure.
Legacy-data result: Historical JSONL reads and hash chain verification remain available.
Required black-box scenario: GIVEN an editable snapshot without path registration
WHEN its reviewer saves a valid graph
THEN one PostgreSQL receipt commits, serving stays unchanged and replay reads the receipt after restart.
Explicit non-goals: Changes to graph rules, schema, storage layouts or other command routes.
Rewrite risk: none
```

## Routekaart

| Ingang | Autoriteit, gebruik en grens |
| --- | --- |
| Opstarten | `_bind_review_stores` valideert dezelfde database. `_start_review_runtime` registreert de store voor het ledgerpad. De laatst geregistreerde store wint voor gewone padlezers. |
| Beslisboom | `update_decision_graph` en `confirm_decision_graph` gaan naar `decision_review_commands_v1.execute`. Dezelfde gevalideerde store verzorgt de eerste ontvangstcontrole, de hercontrole onder slot, de buffers van eigenaar en savepoint en het schrijven van de ontvangstbevestiging. Alleen deze route kiest de expliciete auditstore op StoreCommand. |
| Native Review | `review_command_for_ledger` bewaart het transactie-eigenaarschap voor de afgebakende lezingen, mutaties en de koppenbatch. De bestaande nesting en rollback blijven leidend. |
| Overige online lezers | MCP, kwaliteitsmetingen, KO-pagina, werkbord, gesloten reviewlus, autorisatie, deelname, broncontext en remaining-cutover gebruiken nog padopzoeking buiten de opdrachtcontext. |
| Overige schrijvers | Onder meer klassewijziging, verwijdering van ongepubliceerde versies, publicatie, annotatie, correctie, revisie, deelname, broncontext en eerste en tweede review gebruiken nog de ledgerfuncties. Testdocumentverwijdering schrijft al rechtstreeks op de store. |
| Historische bestanden | Buiten registratie en opdrachtcontext lezen `read_events(path)` en `verify_ledger(path)` de JSONL-regels in volgorde. De controle vergelijkt zowel de vorige hash als de herberekende eventhash. Bestaande lokale tools blijven werken. |

## Foutbewijs

In beide synthetische PostgreSQL-composities schreef de oude route bij een ongeregistreerd pad een lokaal bestand en gaf succes terug. Dit was een geforceerde ontbrekende registratie. De proef zegt niets over het optreden in productie.

Bij ontbrekende configuratie stopt de opdracht vóór uitvoering. Een mislukte lezing geeft de bestaande opslagfout terug. Een fout bij het legen van de buffer draait de transactie terug. Een geldige lege lijst uit PostgreSQL laat een nieuwe opdracht toe. De test herhaalt de opdracht met dezelfde identiteit na herstart en vereist precies één ontvangstbewijs. De opslag van documenten, verwerking en historie blijft ongewijzigd.
