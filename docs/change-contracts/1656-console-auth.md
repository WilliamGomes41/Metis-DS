# MET-368 · Toegang bij het samenstellen van de console

Change class: B
Rewrite risk: high
Touches lifecycle invariants: no
Promise: De losse console en de HTTP-app gebruiken vanaf constructie dezelfde aanmeldmethode. Alleen de app initialiseert bestaande Entra-koppelingen en trekt oude lokale sessies in.
Proof: [Drie acceptatieproeven](1656-agent-proof.json) · [samenstelling](../../tests/test_console_auth_composition.py) · [HTTP en PostgreSQL](../../tests/test_console_entra_v1.py) · [opstartconfiguratie](../../tests/test_console_auth_startup.py)

## Toegang en opslag

De gekozen strategie leest sessies en bepaalt of lokale aanmelding, accountaanmaak en rolbeheer zijn toegestaan. Beide varianten delen het afmelden en de bestaande accountlijsten. Publieke registratie blijft verboden. Een gewijzigde aanmeldconfiguratie bij installatie breekt de installatie af. Er is geen wijziging aan vrijgavevoorwaarden of aan de kennislevenscyclus.

Op de basisversie accepteerde de losse console met Entra-configuratie een oude lokale sessie. De leesproef gebruikt dezelfde samenstelling als de inventarisatie met PostgreSQL in alleen-lezenmodus. De lokale sessie blijft in opslag geldig tot initialisatie, terwijl de Entra-console haar meteen weigert.

Rewrite target: Selecteer de toegang tot sessies en lokaal accountbeheer bij consoleconstructie.

Why local patching is insufficient: Installatie achteraf laat de losse scriptconsole met andere rechten werken.

Current authority/writer/reader map: Microsoft levert identiteit en rollen. EntraIdentity koppelt en leest accounts en sessies in PostgreSQL. HTTP en inventarisatie gebruiken dezelfde console.

Supported runtime topologies: Entra in productie, lokale test en ontwikkeling, alleen-lezen inventarisatie.

Persisted-state impact: Geen wijziging aan schema, sleutels of bewaartermijnen.

Compatibility/migration plan: Behoud bestaande bindingen en sessietabellen. Test eerst losse samenstelling, daarna HTTP met herstart.

Rollback/recovery plan: Herstel de vorige applicatieversie met dezelfde Entra-configuratie en database. Laat ingetrokken sessies ingetrokken.

Cutover trigger: Vervang installatiepatches zodra beide constructiepaden de toegangsregels toepassen en de bewijstests slagen.

Cleanup/decommission criteria: Geen toekenningen van authenticatiemethodes op instanties meer en geen tweede identiteit bij installatie.

Failure blast radius: Foutieve selectie kan gebruikers buitensluiten of lokale toegang toestaan. Weiger inconsistente configuratie vóór mutatie.

Adversarial proof matrix: Oude lokale sessie vóór en na installatie, configuratiewissel, geblokkeerde gebruiker, afmelding en herstart, leesmodus PostgreSQL.

Domain entity/aggregate: Consoleaccount en sessie.

Invariant(s): Identiteit blijft tenant_id plus object_id. Alleen Entra-sessies in Entra-modus.

Durable state before: workflow.accounts, sessions, entra_identities, entra_sessions en entra_flows.

Durable state after: Dezelfde tabellen, sleutels en accountbindingen.

Transaction boundary: Samenstellen is schrijfloos. Alleen app-initialisatie voert de bestaande prepare-transactie met advisory lock uit.

Failure/recovery result: Bij fouten geen lokale terugval. Herstart na configuratieherstel.

Duplicate execution / idempotency result: Herhaalde initialisatie behoudt bindingen en intrekkingen.

Concurrency result: Bestaande databasevergrendeling serialiseert initialisatie.

Audit/evidence requirement: PostgreSQL-tests met gesimuleerde Microsoft-provider, configuratietests en onafhankelijke tegenproef op de commit.

De gesimuleerde Microsoft-provider vervangt alleen de externe uitwisseling. Operationele controle van echte aanmelding blijft bij MET-89.
