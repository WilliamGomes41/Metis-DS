# MET-310 · Een begrip omschrijven op de richtlijnkaart

Change class: B
Promise: De vraag ‘Wat wordt onder een begrip verstaan? (Begripsomschrijving)’ leidt tot één KO met het begrip en de volledige omschrijving.
Proof: Selecteer begrip en omschrijving uit gescheiden bronfragmenten, herlaad en controleer de gevormde definitie en bijbehorende afbakening.
Touches lifecycle invariants: no
Rewrite risk: none

## Instructie voor de annotator

1. Kies in een bewerkbare richtlijn **Wat wordt onder een begrip verstaan? (Begripsomschrijving)**.
2. Selecteer de tekst met het begrip en de volledige omschrijving. Kies **Uitspraak**. Staan de delen apart, voeg ze dan in leesvolgorde aan dezelfde uitspraak toe. Neem ook de aanhef en alle bepalende lijstregels mee. Je hoeft het begrip geen tweede keer aan te wijzen.
3. Controleer de markeringen. Met **−** verwijder je één deel. Voeg de juiste tekst opnieuw toe. Bij een losse term blijft de kaart een concept.
4. Ontbreekt een onderscheidend criterium, kies dan **Afbakening** bij de betreffende tekst. Je kunt ook **Afbakening automatisch invullen** kiezen. Controleer in de bron of de voorgestelde in- of uitsluiting bij dit begrip hoort. Neem het voorstel pas dan over.
5. Voeg uitleg die nodig is om de omschrijving te begrijpen met **Aanvullende context** toe. Laat algemene informatie over de zorgsetting buiten de omschrijving.
6. Sla op en heropen via een markering of **Opgeslagen annotaties**. Controleer de volgorde, vindplaatsen en koppelingen. Bij een typewissel blijven eerdere koppelingen zichtbaar voor correctie.

### Een andere formulering koppelen

Staat de volledige omschrijving al in de uitspraak en vraagt Metis nog om een aanvulling? Selecteer het begrip binnen de gemarkeerde tekst en kies **Begrip**. Is het begrip al gekoppeld, ga dan direct naar de omschrijving. Selecteer de omschrijving binnen dezelfde uitspraak en kies **Omschrijving**. Controleer het resultaat en sla op. Deze keuzes koppelen de woorden aan de bestaande uitspraak. De kaart krijgt geen extra fragment. Beide delen moeten binnen de uitspraak vallen en mogen elkaar niet overlappen.

## Werkproces

```mermaid
flowchart TD
    A[Bewerkbare richtlijn] --> B[Begripsomschrijving kiezen]
    B --> C[Uitspraak aanwijzen in één of meer delen]
    C --> D{Begrip en omschrijving compleet?}
    D -->|Alleen term| C
    D -->|Ja| E{Afbakening nodig?}
    E -->|Ja| F[Zelf aanwijzen of lokaal voorstel controleren]
    E -->|Nee| G[Handmatige context controleren]
    F --> G
    G --> H[Opslaan en heropenen]
    H --> I[Documentcontrole, vorming en review]
```

## Taak en bronbewijs

De vraag kiest het bestaande type `definition`. De geordende kern bewaart alle fragmenten met hun vindplaats. De velden `defined_term` en `definiens_span` verwijzen elk naar één letterlijk deel binnen de kern. Bij een lijst blijft de volledige omschrijving in de kern. Vaste taalpatronen herkennen een deel van de mogelijke formuleringen. De annotator en reviewer blijven verantwoordelijk voor de betekenis.

K11 gebruikt de bestaande rol `condition`. Alleen op verzoek en met gebonden begrip en omschrijving zoekt de kaart in het bestaande lokale bronvenster naar een expliciete afbakening met dezelfde term. Een gevulde afbakening sluit die actie. Een voorstel heeft pas na overname effect. De bredere veldzoeker volgt in MET-312. Er is geen algemene modelopdracht. Aanvullende context gebruikt `context`. De kaart neemt geen documentsetting over en toont geen aanbevelingssterkte of bewijskracht.

## Grenzen en herstel

De bestaande leesroute bepaalt bevoegdheid, brondocument en revisie. Bij wisselen vervalt een openstaand antwoord. De schrijfroute controleert de aangewezen brontekst bij een nieuwe bevestiging. Een geweigerde bevestiging laat de opgeslagen conceptversie intact. Dezelfde opdracht krijgt het bestaande ontvangstbewijs. Hoofd, versie, generatie en ontvangstbewijs blijven binnen dezelfde transactie.

Er is geen migratie. Oude kaarten worden bij lezen en bouwen niet herschreven. De bestaande vorming, toelating en review blijven eigenaar van het kennisobject. Bij terugdraaien van deze wijziging blijven de opgeslagen rollen en fragmenten leesbaar via de bestaande route.

## Verificatie

De definitieproeven dekken losse en samengestelde selecties, letterlijke bronbinding, bronvolgorde, K11, verlate antwoorden en herstel. De browserproef controleert correctie en beide ingangen op 390 en 1440 pixels. De bouwproef controleert een eerdere definitie en een lijst met afbakening binnen hetzelfde document. De afzonderlijke proef met Smetten p. 6 gebruikt lokaal bronmateriaal. Het bewijs per versie staat in de PR.
