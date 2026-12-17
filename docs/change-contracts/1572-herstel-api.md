# MET-322 · API-toegang na herstel van een workflowarchief

Change class: A
Promise: Na herstel geeft geen oude API-sleutel toegang, ook na heractivering.
Proof: PostgreSQL-herstel, geweigerde uitgifte en HTTP 401, beheercontrole, nieuwe sleutel met begrensde HTTP 200.
Touches lifecycle invariants: yes
Rewrite risk: none

William heeft het vervolg op de proef in #1561 goedgekeurd. De momentopname kent
intrekkingen na export niet. De hersteladapter gebruikt de bestaande intrekking
en schorsing in dezelfde transactie. Geen wijziging van autoriteit, opslaglayout,
archiefversie of online authenticatie.

## Herstelcontract

Lifecycle entity: PostgreSQL API-sleutel en bijbehorende toepassing.
Lifecycle transition: archief naar ingetrokken sleutels en geschorste eerder actieve toepassingen.
Initial durable state: gecontroleerd workflowarchief en leeg afgeschermd PostgreSQL-doel.
Trigger: bevoegde beheerder herstelt het archief offline.
Authorization: bestaande herstelbevoegdheid, daarna uitsluitend bevoegd API-beheer via publisher.
Validation: origineel archief, relaties, schema, leeg doel onder exclusief slot en exacte herstelcontrole.
Mutable entities: nieuwe doelrijen, intrekkingen en schorsingen met nieuwe auditregels.
Immutable entities: archief, accounts, eerdere audit, bestaand publicatiebewijs en inhoud.
Workflow state before: workflow en toegang op het tijdstip van export.
Workflow state after: bestaande sessieprocedure, alle API-sleutels REVOKED, ACTIVE toepassingen SUSPENDED met policy_version + 1.
Release state before: vrijgaven uit het archief.
Release state after: ongewijzigd.
Serving state before: publicatieregister uit het archief.
Serving state after: ongewijzigd, toegang van afnemers afzonderlijk geblokkeerd.
Expected API result: oude sleutel altijd 401, een nieuwe sleutel volgt de gecontroleerde rechten.
Expected UI result: bestaande beheerpagina toont de inactieve toepassingen en ingetrokken sleutels.
Failure result: een fout in de transactie laat het doel leeg. Houd het doel ook bij een latere controlefout afgeschermd.
Restart result: intrekking en schorsing blijven behouden.
Recovery result: elke herhaling naar een nieuw leeg doel vereist opnieuw controle en nieuwe sleutels.
Legacy-data result: zelfde regels na bestaande archiefupgrades. Onvolledige toegangstabellen blijven geweigerd.
Required black-box scenario: export, intrekking, herstel, 401, uitgifte geweigerd, expliciete heractivering en heruitgifte, alleen nieuwe sleutel werkt.
Explicit non-goals: fysiek databaseherstel, externe configuratiesleutels, latere gebeurtenissen reconstrueren of echte sleutels roteren.

GIVEN een geldige sleutel bij export die daarna is ingetrokken
WHEN de beheerder die back-up herstelt
THEN weigert een nieuwe API-instantie die sleutel ook nadat de beheerder de toepassing opnieuw activeert.

## Beheerprocedure

1. Houd het doel geïsoleerd tot alle herstelcontroles slagen. Verifieer PostgreSQL als
   toegangsbron en controleer actuele beheeraccounts en blokkeringen buiten het archief.
2. Meld opnieuw aan als bevoegde publisher. Controleer per tenant en toepassing de actuele
   afnemer, omgeving, documentrechten, scopes en limieten met onafhankelijke gegevens.
   Bij twijfel blijft de toepassing geschorst. Een afgeschreven toepassing blijft afgeschreven.
3. Corrigeer zo nodig de rechten. Activeer alleen de gecontroleerde toepassing bij een
   bevoegde actieve tenant via Instellingen → API Access. Geef daarna een nieuwe sleutel
   uit en draag die veilig over. Controleer audit en toegang vóór openstelling.
4. Houd bij terugval de API gesloten. Oudere herstelsoftware kan oude sleutels opnieuw
   geldig maken. Gebruik voor een nieuwe poging een leeg doel met deze herstelprocedure.
