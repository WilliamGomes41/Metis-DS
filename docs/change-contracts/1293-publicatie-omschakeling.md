# Omschakelen naar Publiceren per kennisobject

Onderdeel van #1293 en MET-199.

- **Change class**: A
- **Promise**: Publiceren biedt voor proza één individuele vrijgaveautoriteit met een losse actie en een bundelactie. Oude mutatieverzoeken veranderen het register niet.
- **Proof**: Oude routes falen zonder registerwijziging. De nieuwe routes, historische downloads, bestaande beslisbomen en Product API zijn via de normale console aantoonbaar bereikbaar.
- **Touches lifecycle invariants**: yes
- **Rewrite risk**: high
- **Lifecycle entity**: Werkrevisie, exacte vrijgave, actieve aanwijzing en historische vrijgavebewijzen.
- **Lifecycle transition**: De productiecompositie met geconfigureerde KO-vrijgave stuurt nieuwe prozavrijgaven naar de bestaande KO-commando's. Een bevestigde legacy documentrelease blijft afzonderlijk intrekbaar.
- **Initial durable state**: Bestaande document- en objectvrijgaven en open werkrevisies.
- **Trigger**: De bevoegde publisher opent Publiceren en bevestigt de getoonde selectie of exacte release.
- **Authorization**: Bestaande rollen en origin-controle. Bewijslezing houdt dezelfde toegang.
- **Validation**: De canonieke object- en documentvalidaties blijven leidend. De documentgrens weigert proza bij KO-vrijgave. De beslisboomactie valideert de verwachte werkrevisie onder de snapshotlock.
- **Mutable entities**: Bestaande geautoriseerde registertransities vanuit hun passende routes.
- **Immutable entities**: Bestaande bronversies, releases, bewijs, hashes en expliciete graafrelease.
- **Workflow state before**: Open en afgeronde werkrevisies naast historische en actieve vrijgaven.
- **Workflow state after**: Dezelfde toestand bij oude routeverzoeken. Expliciete actuele commando's voeren hun bestaande overgang uit.
- **Release state before**: De bestaande releasetoestand.
- **Release state after**: De bestaande releasetoestand bij de omschakeling zelf.
- **Serving state before**: Actieve set uit het bestaande register.
- **Serving state after**: Dezelfde set totdat een bevoegde actuele actie een wijziging commit.
- **Expected API result**: Oude documentreleases blijven met hetzelfde ID en hashes uitleesbaar.
- **Expected UI result**: Proza gebruikt losse KO-vrijgave of een bundel. Beslisbomen houden de ondeelbare graafactie. Bestaande documentvrijgaven hebben een afzonderlijke exacte intrekkingsactie.
- **Failure result**: Oude POST-routes, een veranderd bevestigingstoken en een verkeerde scope wijzigen niets.
- **Restart result**: De registry en bewijsdownloads behouden de opgeslagen uitkomst.
- **Recovery result**: Bestaande exacte intrekkingsreplays behouden hun huidige herstelgedrag.
- **Legacy-data result**: De bestaande links naar documenten en vrijgavehistorie blijven bruikbaar. Historische records worden niet herschreven.
- **Required black-box scenario**: GIVEN bestaande actieve document- en kennisobjectvrijgaven WHEN een oud formulier wordt herhaald THEN blijven beide vrijgaven actief. Actuele commando's werken binnen hun eigen scope.
- **Explicit non-goals**: Automatische conversie van bestaande documentvrijgaven, openbare productie-uitrol en Athena-acceptatie.
- **Rewrite target**: Routekeuze en gebruikersingangen, met hergebruik van de bestaande publicatieautoriteit.
- **Why local patching is insufficient**: Alleen formulieren verbergen laat de oude mutatie-ingangen uitvoerbaar.
- **Current authority/writer/reader map**: Publiceren start, de bestaande kernel en canonical store muteren, Product API en bewijslezing lezen uit dezelfde authority.
- **Supported runtime topologies**: Normale Azure-compositie met KO-bronregistratie en de ondersteunde compositie zonder KO-vrijgave.
- **Persisted-state impact**: De omschakeling schrijft geen bestaande toestand om.
- **Compatibility/migration plan**: Bestaande releases behouden hun exacte bewijs. De oude diagnosebookmark blijft een gerichte redirect. De compositie zonder KO-bronregistratie gebruikt de expliciet benoemde documentactie.
- **Rollback/recovery plan**: Softwareterugzetting behoudt het register. Uitgevoerde publicatiebesluiten worden niet automatisch teruggedraaid.
- **Cutover trigger**: Gezamenlijke productie-uitrol met de bestaande KO-bronregistratie en afzonderlijk Azure-GO.
- **Cleanup/decommission criteria**: De twee oude POST-routes zijn verwijderd. Locaties in de routekaart beschrijven waarom de resterende bewijs- en graafingangen nodig zijn.
- **Failure blast radius**: Eén expliciete opdracht. De omschakeling zelf verandert geen actieve aanwijzing.
- **Adversarial proof matrix**: Herhaal een oud formulier als publisher. Probeer proza via de documentactie, een verouderde beslisboomrevisie, oude links zonder juiste rechten en een KO-release-ID via documentintrekking.

## Routekaart

| Ingang | Bestemming en controle |
| --- | --- |
| `POST /publish` | Vervalt. Losse KO-vrijgave en bundels gebruiken hun bestaande ingangen. De expliciete documentroute blijft voor de ondeelbare beslisgraaf en de ondersteunde configuratie zonder KO-vrijgave. |
| `POST /publish/withdraw` | Vervalt. Een bestaande actieve documentrelease trekt de publisher afzonderlijk in via `/publish/document-release/withdraw`, met het exacte release-ID. Een KO gebruikt zijn bestaande intrekkingsroute. |
| `GET /inzicht/document` | De bestaande bookmarkredirect in Inzicht behoudt document en poging voor bevoegde verwerking. Publisher zonder verwerkingsrechten komt bij publicatiebewijs. Het zelfstandige HTML-scherm is in slice 1 verwijderd. |
| `GET /inzicht/document/<export>` | De bestaande JSON- en CSV-bewijsingangen met dezelfde exportrechten. Publiceren verwijst naar release- en bundelbewijzen. |
| Mijn werk en Actieve publicaties | Mijn werk wijst naar de betreffende werkrevisie in Publiceren. De catalogus blijft leesbaar voor de bestaande leesrollen. |

Publiceren beheert de documentactie zolang er ondersteunde composities zonder
KO-vrijgave zijn. De beslisboomactie blijft de ingang voor de ondeelbare graaf.
De exacte documentintrekking blijft beschikbaar voor documentreleases die nog
actief zijn en voor herstel van dezelfde bevestiging. Inzicht beheert de
bookmarkredirect zolang bestaande links ondersteund worden. De redirect heeft
geen eigen diagnoseweergave en voert alleen een leescontrole uit.
