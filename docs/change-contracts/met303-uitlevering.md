# MET-303 · Laatste controle voor uitlevering

## Besluit van 16 december 2026

Ook het eerder begonnen verzoek A uit de [diagnose](met303-publicatieverzoeken.md)
moet zijn antwoord tegenhouden als de publicatie inmiddels is ingetrokken.
Bij ontbrekend bewijs wordt geen inhoud geleverd. Een verzoek dat al r2 zag
mag nooit r1 gebruiken, ook niet voor een ouderobject, versie of index.

## Grens van de garantie

De API bouwt het antwoord met de gegevens van één verzoek. Na serialisatie
controleert zij opnieuw het bewijs en de actuele bevoegdheid. Het laatste
waarnemingsmoment is de lezing van het actieve register binnen de eindcontrole.
De consument en zijn beleidsversies moeten daarvóór en daarna overeenkomen.
Een gewijzigd register kan ook bij een wijziging aan een ander document
tot een tijdelijke weigering leiden. Het volgende verzoek leest opnieuw.

De broncontrole gebeurt buiten de schrijftransactie voor de gebruiksregistratie.
Bij het vastleggen van een geslaagd antwoord wacht de API eerst op de lokale
database. De laatste rechten- en registercontrole volgt pas wanneer de
registratie kan worden geschreven. Bij weigering rolt ook die registratie terug.

Het register, de bron en de toegangsregistratie hebben geen gezamenlijke
transactie met het netwerk. Een intrekking na het laatste waarnemingsmoment
kan een al vrijgegeven antwoord niet terughalen. Een test met vertraagde
verzending bewijst daarom geen garantie tot ontvangst door de afnemer.

## Afbakening en bewijs

De inhoudsroutes gebruiken een eigen leesprojectie. Referentiecontrole houdt
haar afzonderlijke waarnemingscontract. Er verandert geen publicatieschrijver,
opslagindeling, migratie of historische bron. De verandering kan extra
bronlezingen en wachttijd bij gelijktijdige gebruiksregistratie veroorzaken.
Herhaal de synthetische meting van MET-304 na integratie.

De eerdere diagnose blijft de nulmeting. De regressieproeven gebruiken echte
PostgreSQL-mutaties en synthetische bronbytes. Toets oude en nieuwe verzoeken,
beperkte contextrechten, indexidentiteit, ontbrekend bewijs, intrekking
tijdens de antwoordopbouw, herstart en herstel. Controleer ook dat een
geweigerde uitlevering geen geslaagde gebruiksregistratie achterlaat.

## Wijzigingscontract

```text
Change class: A
Promise: Verstuur alleen inhoud uit één geverifieerde publicatieset die bij de laatste controle vóór verzending nog geldig en toegestaan is.
Proof: Twee overlappende HTTP-verzoeken met echte PostgreSQL-mutatie, finale intrekking en uitval, gevolgd door een nieuwe lezing en herstart.
Touches lifecycle invariants: yes
Rewrite risk: high

William heeft de afzonderlijke reparatie goedgekeurd op 16 december. Dit vervangt de open keuze voor het oudere verzoek in de diagnose. Geen inhoud bij intrekking of ontbrekend bewijs.

Rewrite target: De gedeelde leesprojectie van ProductState en het laatste controlemoment bij inhoudelijke antwoorden.
Why local patching is insufficient: Alleen installatie vergrendelen beschermt latere selectie, contextrechten, index en serialisatie niet.
Current authority/writer/reader map: Het canonieke PostgreSQL-register blijft exclusief gezag voor actieve publicaties. Publiceren, vervangen en intrekken blijven bij de bestaande canonieke schrijvers. De consumentenregistratie beheert rechten. Product API leest documenten, objecten, context, relaties en index, inclusief retrieve, knowledge, documentroutes en updates. Referentiecontrole behoudt haar eigen hercontrole. Bronbewijs via de bestaande verifier. Geen nieuwe schrijver.
Supported runtime topologies: Reële Product API met PostgreSQL en geverifieerde bron, ook bij parallelle verzoeken en herstart. Geïsoleerde fixturemodus blijft apart.
Persisted-state impact: Geen wijziging in schema, register of bronbytes. Bestaande gebruiksregistratie blijft.
Compatibility/migration plan: Voeg verzoekgebonden selectie en eindcontrole toe aan de bestaande routes. Behoud succesvolle responscontracten. Geen migratie, tweede autoriteit of terugval.
Rollback/recovery plan: Blokkeer getroffen uitlevering als bewijs ontbreekt. Herstel de bron of autoriteit en lees opnieuw. Bij terugdraaien van code uitlevering afgeschermd houden tot hertest. Geen gegevensherstel nodig.
Cutover trigger: Alleen na groene regressies, onafhankelijke tegenspraak, verplichte CI en goedkeuring van de exacte commit.
Cleanup/decommission criteria: Geen inhoud meer uit gedeelde veranderlijke velden. Behoud controles op late intrekking. Geen historische data verwijderen.
Failure blast radius: Onterechte uitlevering aan afnemers of tijdelijke weigering bij wijziging tijdens het lezen. Geen mutatie van review of publicaties.
Adversarial proof matrix: Beide volgordes van overlappende lezingen, intrekking, vervanging met gelijke object-ID, verboden oudercontext, gemengde index, bron- of registeruitval, gewijzigde rechten en herstart. Controleer alternatieve routes en referenties afzonderlijk.

Lifecycle entity: PublicationRelease en de actieve uitlevering.
Lifecycle transition: Verzoek start op r1, uitlevering wordt geweigerd als r1 bij de laatste controle niet meer geldig is.
Initial durable state: Actieve r1 met geverifieerde bron en bevoegd account.
Trigger: Een inhoudelijk leesverzoek overlapt een vastgelegde intrekking of vervanging.
Authorization: Geldige identiteit, scope en rechten op object én alle contextdocumenten.
Validation: Controleer actuele publicatie, versie, bronbewijs en rechten vóór verzending tegen het gemaakte antwoord.
Mutable entities: Alleen de tijdelijke projectie per verzoek en de bestaande gebruiksregistratie.
Immutable entities: Bronsnapshot, publicatiebewijs, historische objecten.
Workflow state before: Bestaande workflow.
Workflow state after: Ongewijzigd door de lezer.
Release state before: r1 actief.
Release state after: Door de externe mutatie ingetrokken of vervangen door r2.
Serving state before: r1 beschikbaar voor bevoegden.
Serving state after: Geen r1 na waargenomen intrekking of vervanging. Alleen de actuele bevoegde set kan worden uitgeleverd.
Expected API result: Volledig consistent antwoord of weigering zonder oude inhoud.
Expected UI result: Geen UI-wijziging, alleen de API levert hier uit.
Failure result: Geen inhoud bij ontbrekend bewijs of autoriteit.
Restart result: Opnieuw laden uit het register zonder oude vrijgave.
Recovery result: Na herstel alleen opnieuw geverifieerde inhoud.
Legacy-data result: Geen vrijgave via een oudere lokale kopie of onvolledig bewijs.
Required black-box scenario: GIVEN r1 actief WHEN een intrekking commit terwijl A een antwoord maakt en B de nieuwe toestand leest THEN geen r1 in A of B, ook na herstart blijft r1 ingetrokken.
Explicit non-goals: Geen opslagwijziging, optimalisatie, gewijzigde publicatieschrijver, productietoegang of uitrol.
```
