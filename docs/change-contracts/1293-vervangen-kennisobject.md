# Een actieve kennisobjectversie vervangen

Onderdeel van #1293 en MET-199. Zie het [productiecontract](1293-productie-vrijgave.md).

- **Change class**: A
- **Promise**: Een publisher activeert een definitief goedgekeurde opvolger en beëindigt precies de bevestigde actieve voorganger.
- **Proof**: Publiceren, PostgreSQL, Product API, referentiestatus en herstart tonen dezelfde exacte registerwisseling.
- **Touches lifecycle invariants**: yes
- **Rewrite risk**: high
- **Lifecycle entity**: De actieve KO-aanwijzing, de oude en de nieuwe exacte release en het duurzame bewijs.
- **Lifecycle transition**: Actief A en goedgekeurd A2 worden vervangen A en actief A2.
- **Initial durable state**: A en een onafhankelijke B zijn actief. A2 heeft een eigen exact geldig reviewbesluit en aantoonbare opvolging.
- **Trigger**: De publisher bevestigt A2 met de verwachte actieve release van A.
- **Authorization**: Bestaande publisher-rol, vertrouwde origin en toegestaan kanaal.
- **Validation**: Controleer review, bron, pakket, exacte lineage, verwachte release en verplichte afhankelijken opnieuw onder de schrijfbarrière.
- **Mutable entities**: Actieve aanwijzingen wijzigen atomair. De nieuwe release en het vervangingsbewijs worden toegevoegd.
- **Immutable entities**: Behouden bron, canonieke versie, reviews en oorspronkelijk vrijgavebewijs van de voorganger.
- **Workflow state before**: Open werk en definitief goedgekeurde A2.
- **Workflow state after**: Dezelfde werkrevisies en reviewbesluiten.
- **Release state before**: A en B actief.
- **Release state after**: A historisch vervangen, A2 en B actief.
- **Serving state before**: A en B uitleverbaar.
- **Serving state after**: A2 en B uitleverbaar.
- **Expected API result**: Oude referentie is vervangen, nieuwe referentie is actief en de onafhankelijke payload blijft identiek.
- **Expected UI result**: Publiceren toont de actieve voorganger, de goedgekeurde opvolger en eventuele afhankelijken die vervanging blokkeren.
- **Failure result**: Ongeldige opvolging, stale bevestiging, verplichte afhankelijke of precommitfout behoudt de oorspronkelijke set.
- **Restart result**: Alleen de opvolger en onafhankelijk actieve items worden uitgeleverd.
- **Recovery result**: Identieke herhaling geeft de bestaande nieuwe release terug. Gewijzigde herhaling of een verouderde verwachte voorganger wordt geweigerd.
- **Legacy-data result**: Bestaande documentvrijgaven behouden hun eigen commando en uitlezing.
- **Required black-box scenario**: GIVEN A en B actief en A2 goedgekeurd WHEN een publisher A2 als vervanger van A bevestigt THEN toont het register A2 en B, met historisch bewijs voor A.
- **Explicit non-goals**: Bundels, productie-cutover, Athena-acceptatie en automatische inferentie van opvolging.
- **Rewrite target**: Gebruik de bestaande individuele vrijgaveautoriteit, registry en audit.
- **Why local patching is insufficient**: Een losse tweede vrijgave kan ten onrechte twee releases actief maken of historische traceerbaarheid verliezen.
- **Current authority/writer/reader map**: Review beheert de inhoudelijke versie en opvolging. Publiceren bevestigt. De canonical store valideert en wisselt. Product API en bewijslezing projecteren de uitkomst.
- **Supported runtime topologies**: De productiecompositie met Azure Console en Product API, plus geïsoleerde PostgreSQL-tests.
- **Persisted-state impact**: Het bestaande vrijgavebewijs bevat de exacte voorganger. Het bestaande auditlog bewaart de supersessie.
- **Compatibility/migration plan**: Bestaande records zijn leesbaar zonder conversie. Gebruik bestaande kolommen en audit.
- **Rollback/recovery plan**: Op fout vóór commit blijft de vorige aanwijzing staan. Een gecommitteerde wissel wordt niet automatisch teruggedraaid.
- **Cutover trigger**: Gezamenlijke #1293-release na beoordeling, CI en afzonderlijk Azure-GO.
- **Cleanup/decommission criteria**: De legacy documentacties volgen slice 7.
- **Failure blast radius**: Eén voorganger en één opvolger binnen dezelfde canonical transactie.
- **Adversarial proof matrix**: Uitgediende bevestiging, gelijktijdige intrekking, gewijzigde replay, actieve afhankelijke, fout vóór commit en herstart na commit.

Binnen dezelfde bronsnapshot bewijst de opgeslagen revisieketen dat de
goedgekeurde versie voortbouwt op de exacte actieve versie. Bij een nieuwe
bronversie kiest de publisher de voorganger expliciet uit de actieve releases
van eerdere snapshots in dezelfde geregistreerde bronlijn en hetzelfde kanaal.
De bevestiging legt die release, bronsnapshot, objectversie en hash vast. De
nieuwe release neemt de bestaande objectlijn over. De bronrelatie biedt de
selectiegrens. Tekstvergelijking bepaalt geen opvolging.
