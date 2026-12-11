# Doelarchitectuur van Metis

**Ontwerpvoorstel voor de evaluatie na stabilisatie en bescherming.** De keuze voor
behoud, gerichte vereenvoudiging of herbouw ligt nog open. Opname van dit document
verandert geen productregel en geeft geen opdracht om modules te verplaatsen.

## Welke vraag wil je beantwoorden?

| Vraag | Waar vind je het antwoord? |
| --- | --- |
| Wie mag beoordelen of publiceren en welk bewijs is vereist? | [Geldende product- en veiligheidsregels](../../PROTOCOL.md), met name §6 en §7 |
| Welke code neemt die beslissing nu en welke test controleert dat? | [Overzicht van domeineigenaren en bewijs](../agents/abstraction-boundaries.md) |
| Hoe willen we verantwoordelijkheden verdelen? | Het ontwerp hieronder |
| Waarom is eerder een keuze gemaakt? | [Architectuurbesluiten](../adr/) en [wijzigingsbesluiten](../change-contracts/) |
| Wat is ingepland en wie voert het uit? | [Linear-project continious improvement](https://linear.app/metis-phoenix/project/continious-improvement-777c4a22e4f2) |

Bij een conflict geldt de [bestaande rangorde](../../PROTOCOL.md#1-normatieve-hiërarchie).
Een wijziging van blijvende eisen volgt [§15](../../PROTOCOL.md#15-wijzigingsgovernance-vanaf-v4).
Leg de onderbouwing van een ontwerpkeuze vast bij het besluit en verwijs ernaar
vanuit dit overzicht. Houd planning en voortgang in Linear.

## Van bron naar uitlevering

Metis moet kunnen uitleggen welke bron een uitspraak ondersteunt, wie precies
die versie heeft beoordeeld en via welke vrijgave ze beschikbaar kwam.
Onderstaand schema toont de gegevensstroom. De pijlen geven geen Python-imports
of afzonderlijk te installeren diensten aan.

```mermaid
flowchart LR
    B[Bron en versie] --> V[Vorming]
    V --> K[Kandidaat met bronbewijs]
    K --> R[Review]
    R --> P[Publicatiecontrole]
    P -->|Bevoegde vrijgave| G[Actieve release]
    G --> U[Uitlevering]
    R -->|Correctie| H[Nieuwe werkversie]
    H --> V
```

## Verdeling van verantwoordelijkheden

| Onderdeel | Voorgestelde verantwoordelijkheid | Grens |
| --- | --- | --- |
| Console en API | Identiteit en invoer doorgeven, uitkomst tonen | Een zichtbare knop verleent geen bevoegdheid. |
| Vorming | Bronverwijzingen, context en kandidaatversie samenbrengen | Een voorstel geeft geen goedkeuring. |
| Review | Beoordelingsplicht en besluit koppelen aan actor en exacte versie | Een teller of schermstatus vervangt geen reviewkoppeling. |
| Publicatie | Gereedheid bepalen en bij vrijgave de bevoegdheid en actuele versie toetsen | Gereedheid alleen veroorzaakt geen schrijfactie. |
| Uitlevering | De actieve vrijgave en haar bronbewijs raadplegen | Een zoekindex mag ingetrokken kennis niet opnieuw beschikbaar maken. |
| Opslag en integriteit | Identiteit reproduceerbaar berekenen en samenhangende wijzigingen atomair vastleggen | Een ontbrekende lezing mag niet als een geldige lege uitkomst doorgaan. |

### Afhankelijkheden en foutgedrag

- De webapp registreert routes. Een route roept de verantwoordelijke bewerking
  aan. Die bewerking hoeft de schermopbouw niet te kennen. Deel een regel bij de
  eigenaar en voorkom dat twee domeinen elkaar daarvoor moeten importeren.
- Geef de voor een besluit relevante actor, documentversie en opdracht expliciet
  door. De verantwoordelijke bewerking controleert die gegevens. Een meegegeven
  vlag is op zichzelf onvoldoende. Context voor diagnostiek of een transactie
  kan een andere levensduur hebben.
- Gebruik voor canonieke identiteit de [integriteitskern](../../src/integrity_kernel.py).
  Onderzoek bij andere hashes eerst het doel en de gevolgen voor historische
  verificatie. Een andere serialisatie kan bestaand bewijs onleesbaar maken.
- Bewaar bij een schrijfopdracht de versiecontrole, de bijbehorende gegevens en
  het auditbewijs binnen de aangewezen transactie. Controleer bij een late fout
  na herstart zowel de opgeslagen toestand als het resultaat van een herhaling.
  Zie [Review-mutaties](bounded-review-mutations-729.md) en
  [documentopslag](operational-document-inputs-950.md).

### Voorbeeld voor de evaluatie

Een goedgekeurd object heeft geen open taak voor de reviewer. Als het lezen van
de koppelingen intern mislukt, heeft Metis onvoldoende informatie om opnieuw een
taak aan te bieden. Het gewenste gedrag is een herkenbare melding dat de
werkvoorraad niet betrouwbaar kan worden bepaald. Het opgeslagen besluit blijft
intact. Een geslaagde lezing met nul koppelingen gaat wel naar de gewone
beoordelingsregels.

Toets dit verschil op werkbord, inventaris en batchroute. Controleer ook een
tweede reviewer en een verouderde revisie. Vergelijk vóór en na het aantal
uitvoerbare taken, de aangeboden acties en de opgeslagen besluiten.

## Eerst stabiliseren en beschermen

De [importcontrole](../../scripts/check_import_cycles.py) en de
[architectuurcontrole](../../scripts/check_architecture_boundaries.py) bestaan al.
Een groene uitslag zegt alleen iets over de patronen die deze controles herkennen.

| Te toetsen risico | Bewijs voor de evaluatie |
| --- | --- |
| Onvolledige invoer verandert een beslissing | Vergelijk een geldig leeg resultaat, ontbrekende lezer en interne leesfout. Controleer werkvoorraad en uitblijven van een onterechte vrijgave. |
| Een kopie van canonieke hashing blijft onopgemerkt | Laat de controle falen op zowel een directe kopie als een kopie via een hulpfunctie. Controleer historische voorbeelden. |
| Afhankelijkheden groeien opnieuw | Meet cycli en lokale imports afzonderlijk. Toon met een negatieve proef dat een nieuwe overtreding elders niet wegvalt tegen een verwijdering. |
| Een module trekt steeds meer verantwoordelijkheden aan | Vergelijk domeinbeslissingen en afhankelijkheden per module. Gebruik regelaantal als aanleiding voor onderzoek. |
| Tests schrijven de implementatie voor | Toon dat een interne hernoeming slaagt en een opzettelijk verkeerde uitkomst faalt. Behoud doelbewuste architectuurcontroles. |

De aanvullende controles in deze tabel zijn voorstellen totdat uitvoerbaar bewijs
op de beoordeelde commit beschikbaar is.

## Beslissen na de evaluatie

Herhaal de metingen met dezelfde definities op de begin- en eindcommit. Vermeld
overgeslagen tests, resterende risico’s en wat alleen lokaal is aangetoond.
Vergelijk ook de doorlooptijd en geraakte modules van vergelijkbare wijzigingen.

- **Behouden** als de uitkomsten betrouwbaar zijn en wijzigingen binnen de
  verantwoordelijke onderdelen blijven.
- **Gericht vereenvoudigen** als dezelfde wijziging herhaaldelijk meerdere
  eigenaren raakt. Probeer eerst één afgebakende route en vergelijk het bewijs.
- **Herbouw overwegen** als aantoonbare problemen na die proef blijven bestaan.
  Leg dan alternatieven, migratiekosten, herstelpad en acceptatiebewijs ter
  beslissing voor.

Open blijven de gewenste omvang van beide consolemodules, de noodzaak om de
overervingsketen af te vlakken en de uitfasering van opslagvarianten. Voor dat
laatste zijn de werkelijk gebruikte combinaties van `document_storage_version`
en `processing_storage_version` en een geslaagde herstelproef nodig.
