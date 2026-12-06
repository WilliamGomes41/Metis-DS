# Publiceren per kennisobject op metis.venvn.nl

Op 6 december 2026 gaf William akkoord om #1293 af te maken voor metis.venvn.nl.
De eerste livegang omvat de Product API. Athena krijgt daarna een eigen
acceptatie. De Console heeft één deploymentomgeving. De geïsoleerde
PostgreSQL-proeven draaien tijdens ontwikkeling en CI.

De gezamenlijke productie-uitkomst omvat vrijgeven, vervangen en intrekken per
kennisobject en atomaire bundelvrijgave. De voorwaarden uit het
[publicatiecontract](1293-publiceren-per-kennisobject.md) blijven gelden. Een
bestaande actieve documentvrijgave blijft uitleverbaar tot haar expliciete
omschakeling. De uitvoerbare Azure-overgang krijgt afzonderlijk GO op de
bewezen releasecommit.

## Eerste implementatiestap voor productie

- **Change class**: A
- **Promise**: De Azure Console kan een exact goedgekeurde zelfstandige KO-versie met geverifieerde bronregistratie vrijgeven in hetzelfde register dat de Product API gebruikt.
- **Proof**: De Azure-compositie gebruikt dezelfde PostgreSQL-schema's, normale publisher-route en geverifieerde Blob-transportgrens. Een exact goedgekeurd KO blijft na herstart leesbaar, naast een onafhankelijke open reviewtaak en een bestaande documentvrijgave.
- **Touches lifecycle invariants**: yes
- **Rewrite risk**: high
- **Lifecycle entity**: Bron, werkrevisie, exacte KO-versie, vrijgave en actieve registeraanwijzing.
- **Lifecycle transition**: De publisher bevestigt een exact pakket met geregistreerde gebruiksrechten voor het productiekanaal. De bestaande canonical transactie bewaart de release en maakt haar actief.
- **Initial durable state**: Een geldige bronsnapshot, een definitief goedgekeurd KO, een open peer en geen actieve documentvrijgave in dezelfde documentlijn.
- **Trigger**: De publisher verstuurt de normale bevestiging in Publiceren.
- **Authorization**: De huidige publisher-rol, de vertrouwde Console-origin en expliciet ingeschakelde productieconfiguratie. Product API-rechten blijven van toepassing.
- **Validation**: Controleer actuele reviewbinding, bronhash, Blob, bronregistratie, context, werkrevisie, kanaal en exacte afhankelijkheden. Een ontbrekende registratie blokkeert de vrijgave.
- **Mutable entities**: Bestaande Canonical-tabellen bewaren vrijgave, bewijs en registeraanwijzing.
- **Immutable entities**: Bronbytes, reviewbewijzen, eerdere vrijgaven en canonieke objectversies.
- **Workflow state before**: Open werkrevisie.
- **Workflow state after**: Dezelfde open werkrevisie en peer.
- **Release state before**: Geen actieve vrijgave in de KO-lijn.
- **Release state after**: Eén actief vrijgegeven KO voor het bevestigde kanaal.
- **Serving state before**: Het doelobject ontbreekt in het register.
- **Serving state after**: Het exacte doelobject is actief en de bestaande documentvrijgave elders blijft actief.
- **Expected API result**: Een geautoriseerde lezer ontvangt de exacte KO-versie met release-ID en herkomst.
- **Expected UI result**: Publiceren toont een bevestiging en vervolgens de vastgelegde vrijgave.
- **Failure result**: Verouderd bewijs, verkeerde origin, verkeerd kanaal, ongeldige Blob of ontbrekende herkomst verandert de actieve set niet.
- **Restart result**: De Azure Console leest per actieve release het exacte bronbewijs en verifieert de bronbytes. De Product API herstelt haar projectie vanuit het register.
- **Recovery result**: Dezelfde bevestiging retourneert de bestaande release. Bij een onderbroken pre-commit blijft de actieve set gelijk.
- **Legacy-data result**: Bestaande documentvrijgaven en proefvrijgaven houden hun bewijs, identiteit en uitlezing. De twee kanaalconfiguraties zijn wederzijds uitsluitend.
- **Required black-box scenario**: GIVEN een open werkrevisie met A goedgekeurd en B open WHEN een publisher A via de Azure Console bevestigt THEN leest de Product API exact A na herstart en blijft B in Review.
- **Explicit non-goals**: Azure-deployment, werkelijke aanpassing van app-instellingen, omzetting van bestaande documentvrijgaven en Athena-acceptatie. Vervangen, intrekken en bundels blijven onderdeel van de gezamenlijke release.

## Autoriteit en omschakeling

- **Rewrite target**: De bestaande KO-schrijfroute en Azure-startuitlezing ondersteunen het productiekanaal.
- **Why local patching is insufficient**: De proef weigert Azure en de Azure-startuitlezing zoekt releasebewijs per document. Een KO-vrijgave sluit het document niet.
- **Current authority/writer/reader map**: De bestaande Console en workflowbarrière autoriseren het gekozen pakket. De canonical transactie schrijft het register. De Azure-startcontrole, canonical proof reader, Product API, referentiecontrole en compiled knowledge lezen het exacte bewijs per release. Blob bewijst de bronbytes. De ingestelde bronregistratie levert alleen de nog te bevestigen rechten en herkomst, gebonden aan de bronhash.
- **Supported runtime topologies**: De huidige Azure Web App met PostgreSQL en immutable Blob, plus de geïsoleerde PostgreSQL-proefcompositie voor de bestaande testmodus.
- **Persisted-state impact**: Het bestaande vrijgavebewijs krijgt het feitelijke kanaal. Canonieke of workflowtabellen krijgen geen nieuw schrijfpunt.
- **Compatibility/migration plan**: Bestaande document- en proefvrijgaven blijven leesbaar. De scopebarrière blijft gelden onder de logische documentlock. Bronregistraties gelden per SHA-256 en veranderen oude bewijzen niet.
- **Rollback/recovery plan**: Uitschakelen stopt nieuwe KO-mutaties. De exacte leeskant blijft beschikbaar voor al vastgelegde vrijgaven. Kies bij een uitrol na de eerste KO-commit een terugvalimage met die leeskant.
- **Cutover trigger**: Voeg deze wijziging met slices 5–7 samen in de bestaande releasegrens. Activeer in de Azure Web App pas na een afzonderlijk uitrolakkoord.
- **Cleanup/decommission criteria**: De oude documentmutaties worden in slice 7 pas omgeschakeld als hun callers en de compatibiliteitsbewijzen zijn afgedekt.
- **Failure blast radius**: Eén selectie en één registertransactie. Foutieve configuratie kan geen goedkeuring, bronbewijs of scopeconflict omzeilen.
- **Adversarial proof matrix**: Beproef onbereikbare Blob, verkeerde bronhash, ontbrekende bronregistratie, oude bevestiging, Azure-herstart, uitschakeling na commit, ongeldige origin en een actieve vrijgave uit een andere scope.

## Configuratie voor de gezamenlijke release

De operator registreert de gecontroleerde rechten en herkomst van de beoogde
bronnen via de bestaande beveiligde Azure-appconfiguratie. De instelling
`METIS_KO_RELEASE_SOURCES` bevat per bron-SHA-256 de velden `license`,
`author` en `persistent_id`. Het vrijgavebewijs bevriest de waarden zoals
bevestigd. Zonder instelling staat de schrijfroute uit. Een bron zonder
registratie blijft geblokkeerd voor vrijgave. De runtime accepteert de
productie-instelling alleen in Azure met overeenkomende Canonical- en
workflowdatabaseconfiguratie en een immutable bronopslag.

Rol eerst de gezamenlijke image uit met de productieactie uitgeschakeld. Toets
de compatibele exacte leeskant op dezelfde image en vraag apart GO voor het
inschakelen van de productieactie. Uitschakelen blijft de directe terugvaloptie
voor de schrijfroute. Een terugval naar een eerder image na de eerste mutatie
vereist dat dat image de inmiddels vastgelegde vrijgaven kan blijven lezen.
