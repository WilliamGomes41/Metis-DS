# Kennisobjecten per documentversie samen vrijgeven

Onderdeel van #1293 en MET-199.

- **Change class**: A
- **Promise**: Een publisher selecteert exacte goedgekeurde KO-versies van één documentversie en geeft de volledige selectie in één commit vrij.
- **Proof**: Publiceren, PostgreSQL, bewijsdownload en Product API tonen dezelfde selectie. Een fout of gewijzigde selectie laat de actieve set intact.
- **Touches lifecycle invariants**: yes
- **Rewrite risk**: high
- **Lifecycle entity**: Exacte objectvrijgave, registeraanwijzing en bundelbevestiging.
- **Lifecycle transition**: Alle gekozen vrijgaveklare objecten gaan samen naar actief. Ieder lid behoudt zijn eigen vaste vrijgave.
- **Initial durable state**: Een werkrevisie met goedgekeurde kandidaten en eventueel onafhankelijk open werk en bestaande actieve releases.
- **Trigger**: De publisher bevestigt de voorvertoonde documentversie, het kanaal en de exacte lijst met itemversies en pakkethashes.
- **Authorization**: Bestaande publisher-rol, vertrouwde origin en toegestaan kanaal.
- **Validation**: Gebruik per lid de enkelvoudige vrijgavecontrole. Vergrendel de werkrevisie, valideer alle selecties en verifieer exacte afhankelijkheden in het register bij opslag.
- **Mutable entities**: Actieve aanwijzingen en nieuw duurzaam bundel- en releasebewijs.
- **Immutable entities**: Bronsnapshot, bestaande releases en bron-, review- en contextbewijs.
- **Workflow state before**: Goedgekeurde leden, eventueel open werk.
- **Workflow state after**: Dezelfde werkrevisies en besluiten.
- **Release state before**: De nieuwe leden hebben nog geen vrijgave.
- **Release state after**: Elk gekozen lid heeft precies één eigen duurzame release. Eén bevestiging legt de groep vast.
- **Serving state before**: Bestaande actieve set.
- **Serving state after**: De bestaande set plus exact de gekozen leden.
- **Expected API result**: Alleen de toegevoegde exacte versies worden via de bestaande Product API actief.
- **Expected UI result**: Per documentversie beschikbare en geblokkeerde keuzes, een controle van de exacte selectie en één ontvangstbewijs.
- **Failure result**: Elk ongeldig lid of mislukte schrijfhandeling maakt de hele groep ongedaan.
- **Restart result**: De opgeslagen groep en afzonderlijke actieve statussen blijven leesbaar.
- **Recovery result**: Een identieke bevestiging levert dezelfde bundel op. Een hergebruikte bevestiging met andere invoer wordt geweigerd.
- **Legacy-data result**: Bestaande document- en afzonderlijke objectvrijgaven blijven leesbaar en werken binnen hun eigen scope.
- **Required black-box scenario**: GIVEN A en B zijn goedgekeurd en C staat open WHEN de publisher A en B samen bevestigt THEN worden exact A en B actief en blijft C open.
- **Explicit non-goals**: Omschakeling van legacy documentvrijgave, live deployment en Athena-acceptatie.
- **Rewrite target**: De bestaande publicatieschrijver werkt voor meerdere afzonderlijke objectreleases binnen één native workflow- en registertransactie.
- **Why local patching is insufficient**: Meerdere afzonderlijk gecommitteerde verzoeken kunnen een gedeeltelijke bundel publiceren.
- **Current authority/writer/reader map**: Workflow levert exacte beoordeling. De bestaande canonical store schrijft registry, releases en audit. De Product API en bewijslezing lezen dezelfde records.
- **Supported runtime topologies**: Azure Console en Product API met dezelfde PostgreSQL-autoriteit en de ondersteunde geïsoleerde PostgreSQL-tests.
- **Persisted-state impact**: Het bestaande auditlog bewaart één ontvangstbewijs met de bevestiging en de exacte individuele release-ID's.
- **Compatibility/migration plan**: Bestaande tabellen en individuele releasevorm blijven bruikbaar zonder dataconversie.
- **Rollback/recovery plan**: De native transactie draait een gedeeltelijke schrijfhandeling terug. Na commit meldt herhaling het oorspronkelijke resultaat en verandert geen actieve aanwijzing.
- **Cutover trigger**: Gezamenlijke #1293-release na ketenbewijs en afzonderlijk Azure-GO.
- **Cleanup/decommission criteria**: Slice 7 zet de overblijvende legacy-ingangen om.
- **Failure blast radius**: Eén selectie binnen één documentversie. De overige actieve vrijgaven behouden hun status.
- **Adversarial proof matrix**: Ongeldig of verouderd lid, afhankelijkheid binnen en buiten de groep, dubbele en gewijzigde replay, fout tijdens schrijven, scopeconflict en herstart.

Een verplichte afhankelijkheid mag al actief zijn of in dezelfde bundel met de
exacte goedgekeurde versie meekomen. De kernel verwerkt afhankelijke leden na
hun vereiste leden. De registratie van een lid verandert de andere leden alleen
voor zover de bestaande afhankelijkheidsregels intrekken of vervangen blokkeren.
