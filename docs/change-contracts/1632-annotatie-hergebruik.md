# MET-313 · Een bevestigde passage op meer kaarten gebruiken

Change class: B
Promise: De annotator koppelt een passage eenmaal aan precies de gekozen kaarten en kan deze later gericht hergebruiken of wijzigen.
Proof: Bouw en heropen A, B en C met algemene context, één gedeelde voorwaarde en rationale voor A en B, en één lokale uitzondering voor B.
Touches lifecycle invariants: no
Rewrite risk: none

## Instructie voor de annotator

1. Bewaar de uitspraken op de afzonderlijke kaarten. Controleer en bevestig op de bronkaart de passage met de juiste functie. Een open voorstel kun je nog niet delen.
2. Open **Passage delen of hergebruiken** en kies **Delen** bij de bevestigde passage. Selecteer de bedoelde kaarten. Controleer de tekst, alle functies en de lijst met geraakte kaarten. Kies **Koppelen**. Om later een kaart toe te voegen, open je die kaart en kies je **Hier hergebruiken** bij de passage van de bronkaart.
3. Hoort de passage alleen bij één kaart niet meer? Kies op die kaart **Alleen hier ontkoppelen**. De overige kaarten houden de verwijzing. Zou een kaart haar noodzakelijke voorwaarde verliezen, dan blijft de hele groep ongewijzigd. Controleer de voorwaarde op die kaart voordat je de koppeling wijzigt.
4. Is de passage op alle gekoppelde kaarten onjuist? Kies **Nieuwe versie aanwijzen**, selecteer de nieuwe tekst in de bron en kies **Als nieuwe versie gebruiken**. Controleer alle getoonde kaarten en kies **Nieuwe versie opslaan**. Een eerdere versie blijft in de historie staan.
5. Heropen de kaarten. Controleer ook de gegevens die maar op één kaart staan. Ga daarna via Documentcontrole naar bouwen en controleer de nieuwe kennisobjecten.

## Werkproces

```mermaid
flowchart TD
    A[Opgeslagen kaart] --> B[Bevestigde passage kiezen]
    B --> C{Wat verandert?}
    C -->|Koppelen| D[Doelkaarten kiezen]
    C -->|Vervangen| E[Nieuwe passage voor alle gekoppelde kaarten]
    C -->|Ontkoppelen| F[Alleen deze kaart]
    D --> G[Geraakte kaarten controleren]
    E --> G
    F --> G
    G --> H[Rechten, bron, rol en versies controleren]
    H --> I{Alle doelen geldig?}
    I -->|Ja| J[Kaartversies en ontvangstbewijzen samen opslaan]
    I -->|Nee| K[Alles ongewijzigd laten]
    J --> L[Heropenen en bouwen]
```

## Verwijzing en bevoegdheid

De lijst met opgeslagen kaarten levert op verzoek ook de deelbare passages en de versie van het document. Een bevestigde passage is gebonden aan de bronkaart, de onveranderlijke annotatierevisie en de positie in de reeks selecties. De doelkaart verwijst naar die versie. De lokale vastlegging van bronpositie, tekstcontrole en functie wordt vergeleken met het origineel. Een nieuwe versie van de bronkaart verandert het gedeelde fragment niet stilzwijgend. Een lokale aanvulling blijft bij haar eigen kaart.

De route `POST /annotations/share` gebruikt de bestaande schrijfbevoegdheid en documentvergrendeling. De kern controleert de aangeleverde documentbasis, elke actuele revisie, het bereik van de actie en de letterlijke tekst. De gewone kaartopslag kan geen gedeelde verwijzing aanmaken, vervangen of losmaken. Er is geen nieuwe tabel voor groepen of tweede eigenaar voor annotatieversies. Vorming en herstel controleren gekoppelde versies in dezelfde annotatiehistorie.

## Herstel en verificatie

Wijzigingen aan de geselecteerde kaarten en hun ontvangstbewijzen vallen in één transactie. Bij een fout op de tweede kaart vervalt ook de eerste wijziging. Na een verbroken verbinding kan dezelfde opdracht met dezelfde inhoud worden herhaald. Bij een revisieconflict moeten de actuele kaarten opnieuw worden gecontroleerd. Behoud de volledige historie en gebruik bij herstel een lezer die de verwijzingen begrijpt.

De lokale proeven voor delen gebruiken drie kaarten, een gedeelde voorwaarde en onderbouwing, een plaatselijke uitzondering en een ongewijzigde derde kaart. Controleer na herstart de exacte versies en vergelijk de bouwresultaten. De proef met alle drie de vragen in `tests/test_annotation_sharing_postgres.py` controleert ook dat een afbakening bij de begripsomschrijvingen blijft en dat de combinatie van wetenschappelijke onderbouwing en bewijskracht intact blijft bij de kennisbevindingen. Toets op de uiteindelijke basis ook gelijktijdige veldzoekers, scoreduiding, publicatie en uitlevering.
