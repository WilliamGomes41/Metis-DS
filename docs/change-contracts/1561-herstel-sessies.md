# MET-316 · Lokale toegang na workflowherstel

## Besluiten (GO projectlead, 17 december 2026)

William vereist opnieuw aanmelden na herstel. Bewaar accounts, hun koppelingen en audit.
Herstel geen lokale sessie zonder intrekking. Behoud eerdere intrekkingen als geschiedenis.
Bewaar de Entra-koppeling inclusief blokkering. Herstel geen Entra-sessie of aanmeldflow.
Onderzoek API-sleutels alleen synthetisch. De status in het archief blijft voor deze
proef leidend. Stel een herstelde API niet open zonder afzonderlijke controle van alle
intrekkingen sinds de export en een besluit over het herstelbeleid.

Change class: A
Rewrite risk: none

De ingreep beperkt de invoer van de bestaande PostgreSQL-hersteladapter. Geen nieuwe
autoriteit, schema, migratie of wijziging van de online authenticatie. Een archief kan
geen latere intrekking bewijzen. Ook een sessie die toen geldig was vervalt daarom.
De oude software kan zulke sessies terugzetten. Gebruik die bij terugval niet om
archieven terug te zetten. Bij twijfel blijft het doel afgeschermd.

## Herstelcontract

Lifecycle entity: lokale PostgreSQL-sessie van een consoleaccount.
Lifecycle transition: geldig bij export naar opnieuw aanmelden op het herstelde doel.
Initial durable state: gecontroleerd workflowarchief en leeg PostgreSQL-doel.
Trigger: beheerder herstelt het archief.
Authorization: bestaande herstelbevoegdheid en databasecontrole blijven vereist.
Validation: controle van origineel, accountverwijzingen, doel en herstelresultaat.
Mutable entities: nieuwe doelrijen in de hersteltransactie.
Immutable entities: archief, accounts, bewijs, audit en gepubliceerde inhoud.
Workflow state before: export met sessies, accountkoppelingen en beoordelingen.
Workflow state after: dezelfde gegevens behalve niet-ingetrokken lokale sessies.
Release state before: vrijgaven uit het archief.
Release state after: ongewijzigd.
Serving state before: register uit het archief.
Serving state after: ongewijzigd.
Expected API result: API-sleutel volgt de archiefstatus. Lokale tokens verlenen geen toegang.
Expected UI result: medewerker meldt opnieuw aan met het bevoegde account.
Failure result: ongeldige invoer geweigerd, transactiefout laat doel leeg.
Restart result: oude sessies blijven ongeldig, nieuw aangemelde sessie werkt.
Recovery result: controle op exacte verwachte rijen, inclusief eerdere intrekkingen.
Legacy-data result: dezelfde selectie na bestaande upgrades van ondersteunde archieven.
Required black-box scenario: lokale aanmelding, export, afmelding, herstel en nieuwe aanmelding.
Explicit non-goals: API-lifecycle wijzigen, latere accountwijzigingen reconstrueren, fysiek databaseherstel.

GIVEN een geldige sessie bij export die daarna wordt ingetrokken
WHEN de beheerder die back-up herstelt
THEN weigert ook een nieuwe console het oorspronkelijke token, blijven bewijs en register gelijk
en kan een bevoegde medewerker opnieuw aanmelden.

## Bewijs en grenzen

Bij de synthetische proef op PostgreSQL 16 accepteerde de herstelde API-opslag
een sleutel die na export was ingetrokken. De actieve bron weigerde die sleutel.
De proef meet authenticatie in de opslag en bewijst geen levering uit productie.
De beheerders moeten vóór heropening eveneens rollen, blokkeringen en lokale
wachtwoorden met actuele informatie vergelijken. Die gegevens volgen de export.
