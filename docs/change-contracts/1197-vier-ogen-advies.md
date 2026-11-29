# Vier ogen bij risicovolle inhoud

## Besluiten (GO projectlead, 2026-11-28)

1. Vier ogen bij risicovolle inhoud wordt een advies van Metis, niet bindend. De uploader beslist.
2. Dat geldt voor hoog risico, aanwezige risicovelden én een bevestigd type uitzondering.
3. Een document dat nu alleen vanwege de inhoudsregel op een tweede goedkeuring wacht, kan met de door de uploader gekozen goedkeuringen door. De regel geldt bij het lezen.
4. Bij Publicatie blijft een niet-blokkerende melding zichtbaar als het advies niet is gevolgd.
5. Gepubliceerde releases blijven ongewijzigd. Ze worden opnieuw gecontroleerd volgens de regel waaronder ze zijn gepubliceerd (historical_requires_four_eyes blijft voor de controle van bestaande releases).

Dit vervangt de inhoudsgebonden verplichting uit [het besluit van 23 oktober](review-approvals-v2.md). De normcommit van #1198 is de basis van deze uitvoering.

Change class: A
Promise: De uploader beslist hoeveel goedkeuringen nodig zijn. Metis toont het inhoudsadvies per passage en telt bij publicatie hoeveel passages het advies missen.
Proof: Review, publicatiepoort en publicatiescherm op dezelfde werkrevisie met één of twee aangewezen goedkeurders, inclusief herstart en historische herstelcontrole.
Touches lifecycle invariants: yes
Rewrite risk: high
Rewrite target: De actuele lezing van vier ogen bij review en publicatie.
Why local patching is insufficient: Werkvoorraad, individuele actie en documentpoort lezen dezelfde goedkeuringen via verschillende ingangen.
Current authority/writer/reader map: Inleveren schrijft de gekozen configuratie en afgeleide policy. Reviewdeelname schrijft de beheerde policy op envelop en object. Vorming, typebevestiging en revisie schrijven risicofeiten. Review en tweede review schrijven tuple-gebonden beoordelingen. Reviewplicht, routering, annotatiekaart, KO-kaart, metrics en publicatie lezen die gegevens. DurablePublicationConsole publiceert na de readinesscontrole. Canonieke opslag en publicatieregister bepalen historische inhoud en serving. Legacy canonical recovery heeft een eigen historische controle.
Supported runtime topologies: Console en ASGI, beide PostgreSQL-workflowopslagvormen en de bestaande kerneltestadapters.
Persisted-state impact: Bestaande objectversies, hashes, aanwijzingen, bindings en releases blijven intact. Oude risicovlaggen zijn geen zelfstandige autorisatie.
Compatibility/migration plan: Voeg de advieslezing toe en schakel de actuele verplichtingslezers gezamenlijk om. Geen backfill. Versiegebonden aantallen van v1 en expliciet verplichte deelnemers blijven gelden. De projectlead meldt op 28 november dat live nog geen publicaties heeft.
Rollback/recovery plan: Terugzetten van de code herstelt de eerdere strengere regel voor open werk. Een bestaande canonieke publicatie wordt bij herstart vanuit het register hersteld. Geen nieuwe beoordeling of terugschrijven naar een release.
Cutover trigger: Na bewijs op dezelfde head, CI, onafhankelijke toets van de omwegen en Williams letterlijke merge-GO. Deploy is afzonderlijk.
Cleanup/decommission criteria: Geen actuele poort of tweede-reviewroute gebruikt inhoud om een extra goedkeuring te eisen. De historische lezer behoudt zijn eigen regel.
Failure blast radius: Een afwijkende lezing kan review onterecht openen of een ongeautoriseerde publicatie toestaan. Publicatie blijft via de bestaande transactie en alle overige blokkades lopen mee.
Adversarial proof matrix: Vergelijk gekozen en afgeleide policy, legacy zonder policy, beheerde deelname, v1 en v2, oude pending-vlaggen, ontbrekende en verouderde bindings, dubbele identiteit, beide opslagvormen, herstart vóór en na publicatie, terugzetten naar 4.4.0 en afgebroken publicatietransactie. Controleer historische herstelweigering en actuele adviesweergave ook buiten de hoofdroute.

Lifecycle entity: WorkingRevision op één SourceSnapshot.
Lifecycle transition: in_review → ready_for_publication zodra alle gekozen en technische voorwaarden vervuld zijn.
Initial durable state: Een actuele risicopassage met één geldige goedkeuring en een uploaderkeuze voor één.
Trigger: Herlezen van reviewplicht en readiness.
Authorization: Bestaande reviewerbenoeming en publisherrol.
Validation: Exacte tuple, menselijke identiteit, policyprojectie, bron, admission en graaf.
Mutable entities: Open werkrevisie via de bestaande reviewcommando’s. Lezen schrijft niets.
Immutable entities: Bron, historische bindings, canonieke release en hashes.
Workflow state before: Wacht uitsluitend op inhoudsgebonden tweede goedkeuring.
Workflow state after: Gereed zodra de overige controles slagen.
Release state before: Geen release voor de werkrevisie.
Release state after: Alleen expliciete publicatie creëert een release.
Serving state before: Bestaande selectie in het register.
Serving state after: Alleen succesvolle publicatie kan de selectie wijzigen.
Expected API result: Eén bevoegde goedkeuring volstaat bij keuze voor één. Keuze voor twee blijft blokkerend tot beide geldige beoordelingen bestaan.
Expected UI result: Advies per risicopassage in Review en een telling bij Publicatie.
Failure result: Een ontbrekende vereiste goedkeuring of technische fout blokkeert publicatie.
Restart result: Dezelfde eis en hetzelfde advies volgen uit de opgeslagen feiten.
Recovery result: Herstel hergebruikt de eerder geautoriseerde publicatie.
Legacy-data result: Geen herschrijving van oude werkrevisies of releases. Historische manifestcontrole behoudt de eerdere regel.
Required black-box scenario: GIVEN een risicopassage met één gekozen en voltooide goedkeuring WHEN de publisher de gereedheid leest en publiceert THEN verdwijnt de inhoudsblokkade, blijft het advies zichtbaar en blijft de release na herstart beschikbaar.
Explicit non-goals: Reviewerbevoegdheid, AI-uitsluiting, graafreview en deployment.

## Adversariële review op 28 november

- **Inleveren en aanwijzing.** Getoetst met de vier opties van het formulier. Met twee benoemde personen en ‘Nee’ kan elk van beiden als eerste de review afronden. Bij ‘Ja’ houdt één geldige goedkeuring de vereiste tweede review open. Een lezer, vreemde identiteit, dubbele beoordeling of verouderde hash mag geen ontbrekende goedkeuring leveren.
- **Andere lezers.** Hetzelfde uitzonderingsobject is via de reviewkaart, de publicatiepagina en de directe publicatiepoort gelezen. Na herstart bleven de opgeslagen bindings identiek. Het advies was zichtbaar op [Review mobiel](evidence/1197/review-390.png), [Review desktop](evidence/1197/review-1440.png), [Publicatie mobiel](evidence/1197/publish-390.png) en [Publicatie desktop](evidence/1197/publish-1440.png). Chromium controleerde ook de positie van de tekst binnen de viewport en de aanwezigheid van het publicatieformulier.
- **Rollback.** Dezelfde opgeslagen uitzondering, keuze voor twee collega's met ‘Nee’, ene goedkeuring, bronfragmenten en locator zijn aan de publicatiepoort van commit 2fdec122 aangeboden. De oude code retourneerde four_eyes_required. Na opnieuw lezen met 4.5.0 bleef publicatie mogelijk met één adviesmelding. Deze proef liep op PostgreSQL met document_storage_version 0 en 1, telkens na een herstart van de console.
- **Mislukte cutover.** De bestaande injectietest test_real_sql_failure_rolls_back_layout_pin_and_allows_same_preparation faalde de PostgreSQL-transactie vóór en na de layoutupdate. De bronenvelop bleef gelijk, de oude opslagvorm bleef actief en dezelfde voorbereiding kon daarna slagen. Beide bronadapters zijn getest.
- **Historisch herstel.** Een synthetisch historisch manifest met hoog risico en één exacte goedkeuring is geweigerd door de historische herstelpoort. Met een tweede geldige binding lukte dezelfde controle. De manifestbytes bleven gelijk.

Impeccable is toegepast op de bestaande Review- en Publicatieroutes. De detector rapporteerde nul bevindingen op de vier gewijzigde UI-modules. [Reviewdeelname op mobiel](evidence/1197/review-participants-390.png) en [desktop](evidence/1197/review-participants-1440.png).
