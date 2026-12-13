# Rechtstreeks compact opgeslagen document herstellen

- **Change class**: A
- **Promise**: Herstel een rechtstreeks compact ontvangen document met onvoltooide verwerking en hervat alleen het ontbrekende werk.
- **Proof**: tests/test_compact_upload_recovery_postgres.py en tests/test_workflow_chain_recovery_v1.py
- **Touches lifecycle invariants**: yes
- **Rewrite risk**: none
- **Lifecycle entity**: SourceSnapshot en bijbehorende WorkingRevision
- **Lifecycle transition**: Offline herstel van dezelfde werkrevisie op een leeg doel
- **Initial durable state**: Eén compact document met gedeeltelijk geaccepteerd bewijs en één onvoltooide passage in een gecontroleerd archief
- **Trigger**: Herstel van de workflowback-up door de beheerder
- **Authorization**: Bestaande offline herstelroute, uitsluitend op een geïsoleerd testdoel
- **Validation**: Archiefcontrole, leeg doel, verzegeld bewijs, geldige bronbinding en databaseconstraints
- **Mutable entities**: Lege doeldatabase en doelopslag voor bronbestanden
- **Immutable entities**: Bronbytes, documentidentiteit, bewijs en bestaand archief
- **Workflow state before**: processing
- **Workflow state after**: processing, hervatbaar tot expliciet hervatten
- **Release state before**: Geen vrijgave
- **Release state after**: Geen vrijgave
- **Serving state before**: Geen actieve vrijgave
- **Serving state after**: Geen actieve vrijgave
- **Expected API result**: Verwerking is hervatbaar en publicatie is geblokkeerd
- **Expected UI result**: Geen UI-wijziging bij offline herstel, dezelfde werkvoorraad na herstart
- **Failure result**: Ongeldig bewijs weigeren en de database-invoer terugdraaien
- **Restart result**: Identieke bron, werkrevisie, objecten en verwerkingshistorie
- **Recovery result**: Alleen de ontbrekende passage opnieuw verwerken na expliciet hervatten
- **Legacy-data result**: Bestaande archieven blijven hun bestaande bewijscontroles doorlopen
- **Required black-box scenario**: GIVEN een nieuwe compacte upload met onvoltooide verwerking WHEN herstel naar een leeg doel THEN dezelfde werkrevisie hervat zonder herhaling van geaccepteerd werk of vrijgave
- **Explicit non-goals**: Geen schemaverandering, migratie, afbouw van leesroutes, productieactie of nieuw opslagbeleid

## Waarom de volgorde telt

De hersteladapter maakt eerst documentrijen aan met de standaardwaarde 0.
De uitgestelde PostgreSQL-trigger bewaart die versie in `NEW`. Het latere
herstel van de koppeling met het bewijs zet de versie op 1. Bij een nieuwe
compacte upload ontbreekt de oude inline kopie van het bewijs. De eerste
trigger zou de uiteindelijke gegevens dus langs de verkeerde leesroute toetsen.

Laat de controle voor de eerste rij plaatsvinden zolang deze nog geen
bewijs bevat. Het daaropvolgende herstel van de vastgelegde koppeling roept
dezelfde controle aan voor de juiste versie. De bestaande eindcontrole blijft
binnen dezelfde transactie. Bij een afwijkende extractiehash moet PostgreSQL
de volledige invoer weigeren. Herstel het ongewijzigde archief daarna op
hetzelfde lege doel.

## Begrenzing en terugval

De proef gebruikt twee geïsoleerde PostgreSQL-databases, afzonderlijke
bronopslag in geheugen en een gesimuleerde modelaanroep. De nieuwe app leest
het teruggezette archief met de oude instelling voor nieuwe ontvangst.
De bestaande rij blijft compact. Dit bewijst geen herstel van Azure zelf.
Bij een mislukte proef blijft de oorspronkelijke database leidend. Bewaar
het originele archief en gebruik geen gedeeltelijk hersteld doel.

Voor het enige gemelde testbestand is geen conversietraject voorzien.
[De controle door de beheerder](../plans/opslaginventaris-b8.md) blijft
vereist vóór afbouw. De zoekopdracht naar `prepare_operational_inputs` en
`activate_operational_inputs` in src en scripts op d628250f vond alleen de
definities. Dat sluit externe gebruikers of oudere herstelpunten niet uit.
Er vervallen hier geen leesroutes, migraties of hulpmiddelen.
