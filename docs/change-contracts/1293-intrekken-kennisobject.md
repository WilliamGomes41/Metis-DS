# Een actieve kennisobjectversie intrekken

Onderdeel van #1293 en MET-199. Productie-uitkomst goedgekeurd op 6 december
2026. Zie het [productiecontract](1293-productie-vrijgave.md).

- **Change class**: A
- **Promise**: Een publisher kan precies de getoonde actieve KO-versie intrekken terwijl onafhankelijke kennis en reviewwerk beschikbaar blijven.
- **Proof**: Publisher, PostgreSQL, Product API, referentiecontrole en herstart leveren dezelfde intrekkingsuitkomst op. Een afhankelijke, onbevoegde of verouderde opdracht verandert het register niet.
- **Touches lifecycle invariants**: yes
- **Rewrite risk**: high
- **Lifecycle entity**: Actieve KO-aanwijzing, exacte release en duurzaam intrekkingsbewijs.
- **Lifecycle transition**: Het register beëindigt de verwachte actieve versie en legt het besluit en de reden vast.
- **Initial durable state**: Een actieve KO-vrijgave A en een onafhankelijke actieve KO-vrijgave B. Beide hebben onveranderlijk bewijs.
- **Trigger**: De publisher bevestigt A met versie, release-ID en reden.
- **Authorization**: De bestaande publisher-rol, vertrouwde origin en het geconfigureerde kanaal.
- **Validation**: Controleer exacte registrybinding, eerder resultaat en verplichte afhankelijken onder de bestaande schrijfbarrière.
- **Mutable entities**: Actieve aanwijzing en vrijgavestatus veranderen atomair. Audit krijgt het besluit als nieuw record.
- **Immutable entities**: Bron, KO-inhoud, reviewbewijs, release-items en oorspronkelijk vrijgavebewijs.
- **Workflow state before**: Open werkrevisies en bestaande reviewtaken.
- **Workflow state after**: Dezelfde werkrevisies en taken.
- **Release state before**: A en B actief.
- **Release state after**: A ingetrokken, B actief.
- **Serving state before**: A en B uitleverbaar.
- **Serving state after**: B uitleverbaar.
- **Expected API result**: Kennislezing van A geeft 404. De exacte oude referentie is ingetrokken en B blijft actief.
- **Expected UI result**: Publiceren toont de exacte intrekking en behoudt het bewijs.
- **Failure result**: Verouderde selectie, ontbrekende reden, actieve afhankelijke of precommitfout behoudt de ongewijzigde set.
- **Restart result**: A blijft ingetrokken en B actief.
- **Recovery result**: Een identiek verzoek geeft dezelfde intrekking terug. Dezelfde release met gewijzigde reden of actor wordt geweigerd.
- **Legacy-data result**: Bestaande documentvrijgaven en de documentintrekking behouden hun scope.
- **Required black-box scenario**: GIVEN A en B als afzonderlijke actieve KO-vrijgaven WHEN een publisher A met reden intrekt THEN blijft B uitleverbaar, is A historisch raadpleegbaar en behoudt herstart deze toestand.
- **Explicit non-goals**: Vervangen, bundelvrijgave, Azure-uitrol, automatische conversie en Athena-acceptatie.
- **Rewrite target**: Intrekking per KO gebruikt dezelfde canonical transactie en dezelfde registerstatus als documentintrekking.
- **Why local patching is insufficient**: De documentactie selecteert de hele logische documentlijn. De nieuwe actie bevestigt één exacte objectrelease en controleert dependents.
- **Current authority/writer/reader map**: Publiceren en de workflowautorisatie starten de actie. De canonical store controleert en muteert. Product API, referentiecontrole, vrijgavebewijs en Azure-herstart lezen de huidige registry en de opgeslagen audit.
- **Supported runtime topologies**: De normale Azure Console en Product API, plus geïsoleerde PostgreSQL-tests.
- **Persisted-state impact**: Het bestaande intrekkingsbewijs legt de actor-ID voor herhaling vast.
- **Compatibility/migration plan**: Bestaande documentrecords blijven intact. Er is geen dataconversie voor deze overgang.
- **Rollback/recovery plan**: Uitgeschakelde schrijfacties behouden het register. Een intrekking wordt nooit automatisch teruggedraaid.
- **Cutover trigger**: De gezamenlijke release #1293 met CI, beoordeling en afzonderlijk Azure-GO.
- **Cleanup/decommission criteria**: De bestaande documentactie volgt de omschakelgrens van slice 7.
- **Failure blast radius**: Eén actieve aanwijzing binnen één canonical transactie.
- **Adversarial proof matrix**: Probeer verouderde versie en release, dubbele bevestiging, concurrerende afhankelijkheid, andere scope, fouten vóór commit en herstart na commit.
