# MET-312 · Per veld een passage zoeken op de richtlijnkaart

Change class: B
Promise: De annotator krijgt per ontbrekend veld een gericht, onafhankelijk voorstel met controleerbare bronpassages.
Proof: Toon op de drie kaarttypen de passende labels en bewijs dat een beperking in een rationale met één bronselectie ook als toepassing behouden blijft.
Touches lifecycle invariants: no
Rewrite risk: none

## Instructie voor de annotator

1. Kies de vraag en wijs de volledige uitspraak aan. Laat woorden die de toepassing beperken in de uitspraak staan. Een expliciete aanhef kan bij de uitspraak horen.
2. Gebruik **Toepassing automatisch invullen** voor de ontbrekende gegevens. Bij een begripsomschrijving kies je **Afbakening automatisch invullen**. Je kunt ondertussen zelf tekst aanwijzen.
3. Controleer per voorstel de passage en de betekenis. Met **+** neem je de koppeling over. Met **−** wijs je dat voorstel af. Herhaal bij een fout alleen de betreffende zoekopdracht. Aanvullende context wijs je zelf aan.
4. Motiveert een afweging de aanbeveling en beperkt diezelfde tekst het gebruik? Koppel de passage als **Voorwaarde**. Gebruik **+** bij de gekoppelde passage om het bronmenu opnieuw te openen. Kies daar ook **Rationale**. Controleer beide functies na heropenen. Verwijder bij een fout alleen het betreffende label.
5. Vergelijk lokale beperkingen met de gekozen richtlijngegevens. Corrigeer strijdige passages voordat je bevestigt. De kaart kan een concept met beide passages bewaren. De controle herkent letterlijke tegenspraak over hetzelfde onderwerp. Beoordeel zelf verwijzingen en anders geformuleerde tegenstrijdigheden.
6. Begint de sectie met een aparte regel “Voorwaarde: …” of “Alleen bij …” direct voor de aanbeveling of kennisbevinding? Wijs de hele regel aan via **Toepassing → Voorwaarde** als die nog ontbreekt. Je kunt de kaart als concept bewaren. De controle bij bevestiging gebruikt dezelfde herkenningsregel als K04. Bij een eerdere uitspraak in dezelfde sectie kan de regel daarbij horen. Beoordeel dan zelf welke beperking van toepassing is.

## Werkproces

```mermaid
flowchart TD
    A[Vraag en uitspraak] --> B[Medewerker start zoeken]
    B --> C[Selecteer per ontbrekend veld passende bronpassages]
    C --> D{Vaste regel volstaat?}
    D -->|Ja| E[Controleer tekst en vindplaats]
    D -->|Nee, met relevante passages| F[Eén aparte modelvraag voor dit veld]
    F --> E
    E --> G[Voorstel beoordelen of zelf aanwijzen]
    G --> H[Opgenomen functies en conflicten controleren]
    H --> I[Kaart opslaan en heropenen]
    I --> J[Documentcontrole en bouw]
    J --> K[Review en bon met de aan de bron gebonden functies]
```

## Taakgrenzen

| Doel | Taken | Vastlegging |
| --- | --- | --- |
| Voor wie, setting en situatie | K01, K02, K03 | Populatie en twee afzonderlijke keuzes op de situatieregel |
| Voorwaarde, uitzondering en klinische criteria | K04, K05, K06 | Voorwaarde, uitzondering en context met eigen taak |
| Sterkte van een aanbeveling | K07 | Alleen een expliciet bijbehorend sterktelabel |
| Rationale en overwegingen | K08, K09 | Verklarende onderbouwing |
| Wetenschappelijke onderbouwing | K10 | Ondersteunend bewijs |
| Afbakening van een begrip | K11 | Alleen bij het aangewezen begrip |
| Bewijskracht en deskundigenoordeel | K12, K13 | Afzonderlijke zoekers, alleen beschikbaar via de kennisbevinding uit MET-311 |

De bestaande voorstelroute leest de kaart met de rechten van de medewerker. De gekozen vraag begrenst de taken. De code bepaalt de rol. Elke zoekopdracht gebruikt de letterlijke kern met vindplaats, relevante passages en zo nodig de bevestigde waarde van dat veld. Zoekresultaten van andere taken blijven erbuiten. Een leeg of onzeker resultaat laat het veld open. Telemetrie bevat taak, aantallen, uitkomst en tijd. De beoordeling van bronjuistheid gebeurt afzonderlijk.

## Opslag en herstel

Alleen de gewone opslag van de kaart schrijft de geaccepteerde keuzes. De annotatieversie bewaart op één bronpositie per rol de gekozen taken in vaste volgorde. Twee verschillende rollen op dezelfde positie hebben elk een eigen relatie. De bronbinding draagt de taken mee bij het bouwen. Een rationale en overweging verklaren de uitspraak (`explains`). Wetenschappelijke onderbouwing ondersteunt haar (`supported_by`). Bij een gedeelde bewijspositie bewaren de taaklabels beide functies. De enkelvoudige functie blijft voor oudere lezers de ondersteunende rol als die aanwezig is. Review en bon controleren de relatie, versie en bronpositie voordat ze de labels tonen. Een oudere client mag die informatie bij behoud van de relatie niet wissen. De historische vorm zonder taak blijft leesbaar.

De bestaande schrijfcontrole toetst rechten, bron, versie en generatie vóór opslag. Een herhaald commando krijgt het eerdere ontvangstbewijs. Bij weigering blijft de laatste opgeslagen versie behouden. Er is geen migratie. Controleer vóór terugdraaien van de applicatie of de lezer de opgeslagen taken ondersteunt. Bewaar bij incompatibiliteit de versies en herstel met een compatibele lezer.

## Verificatie

De tests voor veldzoeken, taakbinding en de browserkaart toetsen afzonderlijk zoeken, misleidende tekst, correctie, antwoordvolgorde, heropenen en de gebonden bron na bouw. Vergelijk de resultaten per taak met de handmatig beoordeelde referentie uit MET-308. Toets alle drie de vragen samen op de bestaande kaart. Controleer bij kennisbevindingen ook een sterktelabel van een advies en een GRADE-waarde voor een andere uitkomst. Gebruik een gecontroleerde vervanger voor de externe modeldienst. Daarmee wordt de taakafbakening getest. De inhoudelijke kwaliteit van een live model vraagt afzonderlijke beoordeling.
