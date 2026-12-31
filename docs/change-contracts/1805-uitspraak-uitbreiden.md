# MET-466 · Eén uitspraak uit meerdere bronpassages

Change class: C
Rewrite risk: none
Touches lifecycle invariants: no
Promise: Bij uitbreiden, weghalen, terugzetten en heropenen blijven de kaart, de exacte bronposities, de volgorde en alle overige koppelingen behouden.
Proof: Vergelijk de opgeslagen bereiken met de aangewezen bronblokken en controleer de herkomst van de gebouwde uitspraak.

Deze nulmeting beschrijft de bestaande bediening vóór de nieuwe indeling.
Gebruik de [toetslijst](1805-agent-proof.json) bij [MET-466](https://linear.app/metis-phoenix/issue/MET-466).
De voorbeelden zijn fictieve testgegevens.

## Wat blijft er op de kaart staan?

| Proef | Handeling | Verwachting bij opnieuw uitlezen |
| --- | --- | --- |
| AC1 · [Aanbeveling](../../tests/browser_recommendation_check.cjs) | Koppel de doelgroep aan ‘Controleer de huid dagelijks.’ Voeg via **Uitspraak uitbreiden** ‘Bespreek de bevindingen.’ toe. Verwijder daarna de eerste zin en zet die als laatste terug. | Eénzelfde kaart met de eerste zin weer vooraan. De doelgroep en adviesrichting blijven intact. Lijst en bronmarkering openen dezelfde opgeslagen kaart. |
| AC1 · [Begripsomschrijving](../../tests/browser_definition_check.cjs) | Koppel aan ‘Huidletsel’ de afzonderlijke omschrijving ‘Een beschadiging van de huid.’ Haal de omschrijving weg en voeg haar opnieuw toe. | Tijdelijk is de kaart onvolledig. Na herstel wijzen begrip en omschrijving naar hun eigen blok. Afbakening en context zijn ongewijzigd. |
| AC2 · [Kennisbevinding](../../tests/browser_finding_check.cjs) | Selecteer het instrument REPOS en voeg de scoreduiding toe. Leg daarnaast pijn en slaap als afzonderlijke uitkomsten vast. | Na herladen delen instrument en duiding één kaart. Pijn en slaap hebben verschillende kaarten en eigen bewijskracht. Onderzoek en deskundigenoordeel horen bij pijn. |
| AC3 · [Twee rollen](../../tests/test_annotation_task_bindings.py) | Koppel hetzelfde bereik als voorwaarde en onderbouwing. Probeer een verouderde wijziging. Bouw en herstart. | Twee afzonderlijke relaties met K04 respectievelijk K08 en K09. De afgewezen wijziging heeft de opgeslagen kaart intact gelaten. |
| AC4 · [Historische kaart bouwen](../../tests/test_human_annotation_build_postgres.py) | Selecteer ‘De kwetsbare huid’ en ‘verklaart de pijn.’ in verschillende alinea’s. Koppel ‘Alleen bij klachten.’ tussen beide als voorwaarde. | Eén kennisobject met twee kernbereiken. De voorwaarde staat afzonderlijk in de context. |
| Aanvullende [bouwproef met een aanbeveling](../../tests/test_annotation_multiple_core_passages.py) | Combineer ‘Controleer dagelijks de huid.’ met ‘Leg de waarneming vast.’ en koppel ‘Alleen bij roodheid.’ als voorwaarde. | Na bouwen en herstart heeft de uitspraak dezelfde kaart-ID en twee exacte kernbereiken in bronvolgorde. De tussenliggende voorwaarde behoudt haar eigen rol, vindplaats en K04. |

## Herhalen en beoordelen

Gebruik de bestaande Chromium-proeven op 1440 en 390 pixels. Elke breedte draait
afzonderlijk tegen dezelfde lokale testserver. De controles op beide breedtes en
de verwachte schermafbeeldingen blijven verplicht. Controleer bij een latere
vergelijking ook invoer via toetsenbord en aanraking op een toestel.

Vergelijk binnen één uitvoering de kaart-ID en per bereik de rol, het bronblok,
de beginpositie, de eindpositie en de letterlijke tekst. Nieuwe proefdocumenten
kunnen andere ID’s krijgen. Twee bereiken tellen alleen is onvoldoende. Bij een
omgewisseld blok of verschoven grens kan het aantal gelijk blijven.

Voer de bouwproef ook uit met `[en_US.utf8]` naast `[C]`. Zij gebruikt een
historische toelichtingskaart. De browserproeven bestrijken de drie huidige
typen tot en met opnieuw openen. Een volledige bouwvergelijking voor elk
huidig type blijft onderdeel van de eindproef.
