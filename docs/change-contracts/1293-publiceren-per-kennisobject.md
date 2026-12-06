# Publicatie per kennisobject

Besluiten van 6 december 2026 in [#1293](https://github.com/WilliamGomes41/Metis-DS/issues/1293). [#991](https://github.com/WilliamGomes41/Metis-DS/issues/991) bevat de besluitgeschiedenis. Deze uitwerking geldt voor de afgeschermde Metis-proef.

- **Change class**: A
- **Promise**: Een bevoegde publisher geeft één actuele, definitief goedgekeurde KO-versie vrij, terwijl onafhankelijk documentwerk in Review blijft.
- **Proof**: V01 en V04–V08 via PostgreSQL, de console en de Product API. V11, V12 en V27 beschrijven afhankelijkheids- en auditbewijs voor de gezamenlijke release.
- **Touches lifecycle invariants**: yes
- **Rewrite risk**: high

## Levenscyclus van de eerste vrijgave

- **Lifecycle entity**: Exacte KO-versie, haar opvolgerlijn, de bestaande werkrevisie, de release en de actieve registerregel.
- **Lifecycle transition**: Definitief goedgekeurde versie met compleet pakket wordt één onveranderlijke KO-vrijgave en krijgt één actieve aanwijzing in het bestaande register.
- **Initial durable state**: Een open werkrevisie op een onveranderlijke snapshot, KO A met alle exacte actuele reviewbindings en onafhankelijk KO B met een open taak. Voor A bestaat geen actieve voorganger en het document heeft geen actieve documentvrijgave.
- **Trigger**: De publisher bevestigt snapshot, werkrevisie, object-ID, objectversie, canonical hash en kanaal van het getoonde pakket.
- **Authorization**: De bestaande publisher-rol is vereist en wordt opnieuw getoetst aan de schrijfgrens. De Product API gebruikt haar bestaande toegangscontrole. De proef gebruikt uitsluitend synthetische bronnen in een geïsoleerde Metis-omgeving.
- **Validation**: Controleer actuele review en bronbinding, toepasselijke policy, packageerbaarheid, herkomst en alle vereiste afhankelijkheden. Toets daarnaast de toepasselijke snapshot- en integriteitsvoorwaarden. Andere open taken blokkeren uitsluitend bij een bewezen afhankelijkheid of relevante voorwaarde voor de hele snapshot.
- **Mutable entities**: Canonieke opslag krijgt de exacte goedgekeurde versie en bronkoppeling zo nodig erbij. De transactie legt vrijgave, leden, auditbewijs en registeractivatie vast. De werkrevisie ontvangt geen publicatiemutatie.
- **Immutable entities**: Bronsnapshot, vastgelegde reviewbesluiten, canonical hash, vrijgavebewijs en eerder gepubliceerde versies. Latere correctie geeft een nieuwe beoordeelbare versie.
- **Workflow state before**: Werkrevisie in review. B heeft een open taak.
- **Workflow state after**: Dezelfde werkrevisie blijft in review. B heeft dezelfde open taak. De actieve status van A komt uit het register.
- **Release state before**: Er bestaat geen KO-vrijgave voor A en de bevestiging is ongebruikt.
- **Release state after**: Er bestaat één geldige KO-vrijgave voor A en één vastgelegd resultaat voor de bevestiging.
- **Serving state before**: A en B leveren geen resultaten op voor dit proefdocument.
- **Serving state after**: De Product API levert alleen de exacte, geactiveerde A uit voor dit proefdocument.
- **Expected API result**: Een geautoriseerde lezer ontvangt A met exacte versie, herkomst en release-ID. Een herhaald identiek bevestigingsverzoek geeft hetzelfde release-ID.
- **Expected UI result**: De publisher ziet welke versie en kanaal worden bevestigd. Na bevestiging toont Publiceren het registerresultaat. Review blijft B als open werk tonen.
- **Failure result**: Onbevoegde, verouderde of onvolledige bevestiging activeert niets. Een fout vóór canonical commit laat de serving set intact.
- **Restart result**: Herstart herleidt serving uit hetzelfde register. Het bevestigingsresultaat is opvraagbaar zonder tweede vrijgave.
- **Recovery result**: Na een time-out gebruikt herhaling dezelfde bevestigingsidentiteit. De kernel vergelijkt de opgeslagen actor, kanaal, selectie en pakkethashes. Bij verschil volgt weigering.
- **Legacy-data result**: Documentvrijgaven behouden hun exacte releases en rechten. Een eerste KO-vrijgave voor een logisch document met een actieve documentvrijgave wordt geweigerd.
- **Required black-box scenario**: Vanuit Bouw en Review twee onafhankelijke KO's voorbereiden, A definitief goedkeuren, A bevestigen in Publiceren en via de Product API en na herstart exact A terugvinden. Herhaal de bevestiging en bewijs hetzelfde release-ID, één duurzaam bewijsrecord, één registerregel en nul nieuwe bouwopdrachten.
- **Explicit non-goals**: Athena-acceptatie, productie-uitrol, automatische conversie van historische releases, vervangings- of intrekkingsacties en de bundelbevestiging als gebruikersactie. De mutaties voor vervanging, intrekking en bundels krijgen hun eigen bewijs in de vervolgslices.

Gegeven een open werkrevisie met A definitief goedgekeurd en B nog in review, wanneer een bevoegde publisher A exact bevestigt, dan levert het register A uit en blijft de werkrevisie open voor B. Dezelfde bevestiging geeft na herstart dezelfde uitkomst.

## Pakket en afhankelijkheden

Het onveranderlijke vrijgavebewijs bindt actor, moment, bevestiging, kanaal, bron, exacte objectversie/hash, relevante context en onderbouwing, voorganger indien van toepassing en uitkomst. Herkomst bevat bronlocator, bronhash, licentievoorwaarden, auteur of werkgroep en een DOI of gelijkwaardige persistente identificatie. Bevestigde afwezigheid van context is alleen geldig als het actuele beoordeelde dossier die expliciet vastlegt. Ontbrekend verplicht bewijs blokkeert de actie. De Product API leidt het pakket af uit het bevroren bewijs.

Voor een noodzakelijke KO-afhankelijkheid legt de vrijgave de exacte versie en toepasselijke bronbinding vast. Zij moet in het kanaal beschikbaar zijn. Een groep met verplichte, nog onbewezen graaf- of contextafhankelijkheid kan niet als los object worden uitgeleverd. Opvolging volgt een getoetste expliciete lijn en de verwachte actieve voorganger. Vervanging en intrekking worden geweigerd wanneer een actieve afhankelijke versie daarmee verplichte context verliest. Een alternatief telt mee zodra de al beoordeelde binding het toestaat en het in hetzelfde kanaal actief beschikbaar is.

## Gezag, compatibiliteit en omschakeling

- **Rewrite target**: De atomair te publiceren eenheid verschuift voor de proef van een gesloten document naar één KO-versie in een open werkrevisie.
- **Why local patching is insufficient**: Het documentcommando vervangt de actieve documentset en synchroniseert de workflow naar gesloten. Product-uitlezing herleidt bronbewijs nu via een releasezoekactie per snapshot. Beide aannames moeten bij KO-vrijgave aantoonbaar worden begrensd.
- **Current authority/writer/reader map**: Zie tabel. De KO-write gebruikt dezelfde canonical store, bron- en reviewautoriteiten. Het publicatieregister blijft de enige actieve uitleverset.
- **Supported runtime topologies**: De eerste proef gebruikt de PostgreSQL-consolecompositie met testbronnen, een geïsoleerde testdatabase en de normale Product API in REAL-modus tegen dat register. Azure-productie en fixture-uitlezing vallen buiten de proefactivering. De afgeschermde proef gebruikt een expliciete applicatieconfiguratie en databasegrens. Een queryparameter, gebruikersinvoer of geldige publisher-rol bepaalt de activering niet.
- **Persisted-state impact**: Bewaar scope, kanaal, expliciete objectlijn en bevestigingsidentiteit als duurzame releasegegevens in de bestaande canonical opslag. Historische rijen worden niet herschreven. Bevestigingsidentiteit en maximaal één actieve aanwijzing per lijn worden onder de canonical bescherming afgedwongen. De Product API controleert het exacte bewijs per release. Geen tweede register of opgeslagen Athena-projectie.
- **Compatibility/migration plan**: Uitbreiding is additief. Hou afleiding van bestaande documentvrijgaven en bronbewijzen beschikbaar. Documentmutatie en objectmutatie worden onder dezelfde logische documentbarrière gescheiden. Voor een document met een actieve release van de andere eenheid weigert de mutatie. Historische dataconversie en uitfasering van documentacties vereisen een afzonderlijke omschakeling met bewijs.
- **Rollback/recovery plan**: Stop nieuwe proefbevestigingen eerst. Een applicatieterugrol moet vastgelegde KO-releases kunnen blijven uitlezen. De geïsoleerde proef kan vanuit een vastgelegde testbasis opnieuw worden ingericht. Een canonieke commit is gezaghebbend na een fout bij terugmelding.
- **Cutover trigger**: Activeer uitsluitend in de afgeschermde testomgeving na groene PostgreSQL-, API-, autorisatie-, herstart- en compatibiliteitsproeven. Productiecutover vereist de gezamenlijke release en afzonderlijk akkoord.
- **Cleanup/decommission criteria**: Houd de bestaande documentroutes voor hun huidige scope. Slice 7 inventariseert alle ondersteunde aanroepers en verwijdert oude documentcommando's pas na de gezamenlijke omschakelproef. Behoud historie en bewijs.
- **Failure blast radius**: Eén selectie, één registertransactie en in slice 4 één KO. De proefdatabase en synthetische bronnen zijn gescheiden van productie.
- **Adversarial proof matrix**: Zie de tabel met voorbeelden. Deze controles moeten nog op de uiteindelijke implementatie worden uitgevoerd.

| Pad | Huidige eigenaar en vereiste grens |
| --- | --- |
| POST /publish, OperationsConsole.publish, DurablePublicationConsole._publish_locked | Bestaande documentmutatie. Canonieke lock per logisch document blijft gedeeld. Een documentcommando mag geen actieve KO-vrijgave voor hetzelfde document overschrijven. |
| POST /publish/withdraw, withdraw_document, withdraw_logical_document | Intrekking per document blijft exact aan de huidige documentrelease gebonden. Intrekking per KO hoort bij slice 5. |
| publication_readiness_v1, T9, T10 en T11 | Actuele reviewplicht, bronafhandeling en exacte objectversie blijven gezaghebbend. De objectactie gebruikt de bestaande controles in de juiste object- en snapshotscope. Autoriseer en vergelijk de bevestigde versie onder de workflowdocument- en autorisatiebarrière. |
| PostgresCanonicalPublicationStore.persist_published_release en publication_registry | Eén canonical commit legt vrijgave, activering en audit vast. Document- en KO-scope zijn expliciet. Workflowschrijven is geen onderdeel van de succesvolle KO-transactie. |
| release_for_snapshot, documentstatus, workflowhistorie, verwijderfence en reconciliatie | Documentniveaurezultaten blijven documentscope. KO-geschiedenis blijft afzonderlijk vindbaar per release en objectversie. Behoud bron en onveranderlijk bewijs. Reconciliatie van een KO-release sluit de werkrevisie niet. |
| active_publication_rows, published_knowledge_objects, catalogus, referentiecontrole, product_source_authority_v1, Product API en compiled knowledge | Het register blijft de actieve set. Alle uitlezers die canonieke broncontrole doen, gebruiken het bronbewijs van de exacte vrijgave. Bestaande release-ID's en referenties blijven werken. |
| Publiceren, publicatiebewijs, Mijn werk en Documenten | Toon actieve KO-vrijgave naast de nog open werkrevisie. Gebruik bestaande rollen en leesroutes voor historie. |
| Azure broncontrole, legacy-herstel en herstel van documentpublicaties | De proef activeert deze topologieën niet. Aangrenzende herstelroutes mogen een proefrelease niet aanzien voor een gesloten documentrelease. |

De [routekaart van slice 7](1293-publicatie-omschakeling.md) legt de vervallen
POST-routes, de bevestigde beslisboomactie en de ondersteunde bewijsingangen vast.

## Voorbeelden en te bewijzen grenzen

| Proef | Verwachte uitkomst |
| --- | --- |
| Eén KO, onafhankelijke peer | A wordt actief. B behoudt de reviewtaak. Bronbewijs, item en API-uitkomst noemen dezelfde A-versie. |
| Selectie A en C, tussentijdse wijziging C | De hele bevestiging wordt geweigerd. Geen nieuwe actieve regel of vrijgave. Bundelproef voor slice 6. |
| A actief, opvolger A2 gereviewd | A2 neemt bij geldige vervanging atomair de plaats in van exact A. Een verouderde voorganger faalt. Vervangingsproef voor slice 5. |
| X en Y hangen af van exact C | Intrekking of vervanging van C wordt geweigerd zolang een bewezen afhankelijke versie haar verplichte context verliest. Proef voor slice 5. |
| Dezelfde bevestiging gelijktijdig door één actor | Eén opvraagbaar resultaat en één auditbewijs. Een andere inhoud onder dezelfde identiteit faalt. |
| Review- of rolwijziging tegelijk met vrijgave | Een eerdere wijziging blokkeert een verouderde bevestiging. Een latere wijziging herschrijft de eerdere, gesloten vrijgave niet. |
| Afgebroken commit, afgebroken terugmelding en herstart | Vóór commit blijft de set gelijk. Na commit herleidt herstel dezelfde vrijgave uit opgeslagen bewijs. |
| Documentcommando op een objectdocument, objectcommando op een documentrelease | Weigering onder de gedeelde lock. Behoud actieve set, releasehistorie, exports en referenties. |
| Andere runtime of ongeautoriseerde actor probeert de proefactie | Weigering. Controleer ook een geldige publisher in een omgeving waar de proef uitstaat. |


## Proefconfiguratie

De Console zet de proefschrijfroute aan met `CONSOLE_TEST_KO_RELEASE_SOURCES`.
De instelling bevat JSON met per SHA-256 van een vooraf geverifieerde synthetische
bron de velden `license`, `author` en `persistent_id`. De Console accepteert
de instelling alleen buiten Azure, op dezelfde lokale PostgreSQL-database als
de workflow en met een testdatabasenaam. De Product API gebruikt haar bestaande
REAL- en toegangsconfiguratie tegen diezelfde database en de afgescheiden
bronopslag. Het verwijderen van de instelling stopt nieuwe bevestigingen en laat
de vastgelegde vrijgaven leesbaar. Een terugrol naar code van vóór de
kennisobjectvrijgave gebruikt de proefbasis van vóór de activering.
