# MET-309 · Een aanbeveling vastleggen in de richtlijnkaart

Change class: B
Promise: De vraag ‘Wat wordt aanbevolen of afgeraden? (Aanbeveling)’ stuurt de bestaande kaart vóór de kernselectie.
Proof: Kies de vraag, voeg twee fragmenten toe, verwijder en herstel er een en heropen de opgeslagen kaart via beide ingangen. Controleer bronposities, richting en de gebouwde versie.
Touches lifecycle invariants: no
Rewrite risk: none

## Instructie voor de annotator

1. Open een bewerkbare richtlijn. Kies bij **Centrale vraag** de vraag over de aanbeveling. De vragen over begrippen en kennisbevindingen worden in volgende werkpakketten actief. Gebruik in de tussentijd **Andere uitspraak (bestaande werkwijze)** voor die uitspraken.
2. Selecteer de volledige handeling, inclusief woorden die de strekking bepalen, zoals ‘overweeg’, ‘geen’ of ‘alleen’. Kies **Uitspraak** bij de tekst. Voeg bij een opsomming de aanhef, de relevante delen en de verbindende voorwaarde toe aan dezelfde kaart. Geef zelfstandige uitspraken elk een kaart.
3. Met de muis of Shift en de pijltjestoetsen kies je tekst. Escape sluit het menu. Met **−** verwijder je alleen het betreffende deel. Selecteer het opnieuw en voeg het weer toe met **Uitspraak**. Controleer de volgorde en de bronmarkeringen.
4. Wijs een afzonderlijk sterktelabel apart aan. Controleer de richting van de handeling los van de sterkte van de aanbeveling en de kwaliteit van het bewijs. Neem een ontbrekend deel van de uitspraak op als de strekking onduidelijk blijft. De reviewer beoordeelt open betekenisvragen.
5. Voeg toepassingsvoorwaarden en onderbouwing toe via het bestaande menu. Automatisch invullen werkt op verzoek. Controleer ieder voorstel aan de bron, neem het over of wijs het af. Een voorstel uit een aangrenzende aanbeveling hoort niet op deze kaart.
6. Sla de kaart op. Open dezelfde kaart via de markering of **Opgeslagen annotaties**. Controleer de tekst en vindplaatsen vóór afronden en bouwen. Vanuit Documentcontrole opent een eerste selectie de verborgen kaart. Pas na de vraagkeuze wordt de selectie voor de kaart gebruikt.

## Werkproces

```mermaid
flowchart TD
    A[Bewerkbare richtlijn] --> B{Centrale vraag}
    B -->|Aanbeveling| C[Annotator kiest Uitspraak bij de bron]
    B -->|Andere uitspraak| D[Bestaande typering en voorstellen]
    C --> E[Metis controleert de aangewezen tekst met lokale regels]
    E --> F[Annotator beoordeelt context en afzonderlijk sterktelabel]
    F -->|Op verzoek| G[Metis zoekt expliciete aansluitende regels]
    G --> H[Annotator accepteert of weigert per voorstel]
    H --> I[Opslaan en heropenen]
    F --> I
    D --> I
    I --> J[Documentcontrole en bouwen]
    J --> K[Toelating en inhoudelijke review]
```

## Taak en bronbewijs

De gedeelde taakdefinitie staat in `human_annotation_contract_v1.card_tasks`.
De kaart gebruikt de bestaande rollen. De taakcode onderscheidt de bedoeling van een voorstel.
K11–K13 ontbreken bij Aanbeveling.

| Taak | Betekenis | Bestaande rol of functie |
| --- | --- | --- |
| K01 | Voor wie | population |
| K02 | Setting | scope |
| K03 | Situatie | scope |
| K04 | Voorwaarde | condition |
| K05 | Uitzondering | exception |
| K06 | Klinische criteria | context |
| K07 | Afzonderlijk sterktelabel | strength_label |
| K08 | Rationale | evidence / explains |
| K09 | Overwegingen | evidence / explains |
| K10 | Wetenschappelijke onderbouwing | evidence / supported_by |

De knop herkent nu expliciete aansluitende regels voor K01–K05 en K10 binnen het bestaande bronvenster. Een onderbreking of een kern buiten dat venster stopt deze herkenning. Handmatige koppeling blijft mogelijk. De afzonderlijke zoekers en verdere onderscheiding per veld volgen in MET-312. K02 en K03 krijgen elk hun eigen taakcode en delen de bestaande opslagrol. Ook K08 en K09 delen nog een functie. De keuze zelf voegt geen opslagveld toe. MET-314 behandelt de afbouw van de oude route.

## Grenzen en herstel

Op de basisversie `e4b2f85e` liep typering na selectie via een algemeen modelvoorstel. Voor deze vraag leest `annotation_editor_read_v1` het documentprofiel uit de bestaande bronregistratie. De twee bestaande voorstelroutes gebruiken `human_annotation_suggestion_v1.read_card` voor de bevoegde gebruiker, bronbasis, opgeslagen type en revisie. De vraag op het verzoek moet daarbij passen. Het antwoord doorloopt opnieuw de controle op bronbasis en revisie. De kaart negeert achterhaalde antwoorden en waarschuwt bij een onverenigbaar sterktelabel.

`annotation_recommendation_v1.propose` werkt uitsluitend op de gekozen kerndelen. Een herkenbare gebiedende wijs kan bronposities voor handeling en richting leveren. Onzekere richting blijft open. De veldbinder controleert de posities. De gehele kern blijft de bron voor de aanbeveling. De aanvraag voor aanvullende passages gebruikt dezelfde bestaande autorisatie en gebonden bron. Geen van beide vraaggestuurde routes roept een model aan.

Alleen de bestaande annotatieopdracht schrijft het concept of de bevestiging met opdrachtidentiteit, generatie en verwachte revisie in de bestaande transactie. Bij een verloren antwoord herhaalt de kaart dezelfde opdracht. Een verouderde revisie vereist opnieuw lezen. De materialisatie van menselijke annotaties gebruikt de bestaande kandidaatmaker in `knowledge_materialisation_v1`. Bouwen start geen vervangende modelanalyse. Historische kennisobjecten, autorisatie, review en publicatie behouden hun bestaande regels.

## Verificatie

- `test_annotation_recommendation.py`, `test_annotation_suggestions.py` en `test_application_proposal_v1.py` controleren betekenis, bronbinding, taakkeuze, weigeringen en concurrerende wijzigingen.
- `browser_recommendation_check.cjs` en de bestaande kaartproeven controleren muis, toetsenbord, voorstellen, wisselen, heropenen en herstel op 1440 en 390 pixels.
- `test_recommendation_smetten_build.py` toetst de bouwketen met veilige testtekst. Bij de afzonderlijke proef met Smetten p. 32–33 blijven brontekst en privébestanden buiten GitHub.
- De PR koppelt de geteste commit aan de uitkomsten. De tweede richtlijn van AC11, de andere twee vragen en de volledige reeks veldzoekers vallen buiten MET-309.
