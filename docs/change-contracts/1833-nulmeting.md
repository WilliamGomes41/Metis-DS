# MET-467 · Van bronselectie tot Review

Change class: C
Rewrite risk: none
Touches lifecycle invariants: no
Promise: De onderzoeker kan een handeling in de nieuwe werkplek vergelijken met de bestaande invoer, bronpositie, beslissing en herstelroute.
Proof: Lees de kaart opnieuw uit na herstart. Vergelijk twee gelijkluidende passages op positie, verwijder één herstelactie in een kopie en beoordeel een onbekende status ten onrechte als gereed.

[Opdracht](https://linear.app/metis-phoenix/issue/MET-467) · [Toetslijst](1833-agent-proof.json) · [Eerdere nulmeting](1805-uitspraak-uitbreiden.md)

## Document en kaart

D1–D3 gelden voor het document. Een bevestiging heeft een eigen revisie per rol.
Leg per passage het bronblok, begin, einde en citaat vast. Bewaar bij overname op
een kaart ook rol, veldrevisie en het besluit per passage. Een lokale afwijking
wijzigt de documentbevestiging niet. De namen in de laatste kolom zijn de
opgeslagen typen voor aanbeveling, kennisbevinding en begripsomschrijving.

| Code | Betekenis | Rol | Bewijsfunctie | Geldig voor |
| --- | --- | --- | --- | --- |
| D1 | Doelpopulatie | population | – | document |
| D2 | Setting | scope | – | document |
| D3 | Algemene uitsluitingen | exception | – | document |
| K01 | Voor wie | population | – | recommendation, factual_finding |
| K02 | Setting | scope | – | recommendation, factual_finding |
| K03 | Situatie | scope | – | recommendation, factual_finding |
| K04 | Voorwaarde | condition | – | recommendation, factual_finding |
| K05 | Uitzondering | exception | – | recommendation, factual_finding |
| K06 | Klinische criteria | context | – | recommendation, factual_finding |
| K07 | Sterktelabel | strength_label | – | recommendation |
| K08 | Rationale | evidence | explains | recommendation |
| K09 | Overwegingen | evidence | explains | recommendation |
| K10 | Wetenschappelijke onderbouwing | evidence | supported_by | recommendation, factual_finding |
| K11 | Afbakening | condition | – | definition |
| K12 | Bewijskracht | evidence | supported_by | factual_finding |
| K13 | Deskundigenoordeel | evidence | supported_by | factual_finding |

## Herstel bij technische uitval

| Stap | Rol | Bediening | Te controleren uitkomst |
| --- | --- | --- | --- |
| Herstel | Technisch beheer | Open herstelactie | De onderzoeker ziet de gestopte stap zonder beheerlink. De beheerder opent de juiste opdracht. |
| Herstel | Technisch beheer | Behandelaar | Kies de bevoegde ontvanger met pijl omlaag, Tab en Enter. De afgehandelde actie verdwijnt. |
| Herstel | Onderzoeker | Open actuele Documentcontrole | De geselecteerde kennisobjecten en de reden van de onderbreking zijn terug te lezen. |

## Handelingen op de bestaande werkplek

Gebruik de fictieve richtlijnen uit de genoemde proeven in [tests](../../tests).
Alle bestandsnamen hieronder zijn relatief aan die map. De tabellen geven
de verwachte uitkomst en de vindplaats van bewijs. Een verwijzing op zichzelf
bewijst geen nieuwe uitvoering. Vergelijk bij een volgende versie met dezelfde
broninhoud, rol, schermmaat en beginsituatie. Bewaar per uitvoering de eigen
kaart-ID en bronversie. ID’s van nieuw aangemaakte documenten kunnen verschillen.

### AC1 · Inhoud selecteren, lezen en terugkeren

| Begin en rol | Handeling | Controle na heropenen | Foutpad en vervolg | Proef | Ticket |
| --- | --- | --- | --- | --- | --- |
| Onderzoeker, deels genummerde tekst | Vergelijk de vier koppen met de bron en bevestig | De reeks – / 1 / 2 / – blijft staan. Nummer en titel van Inleiding zijn afzonderlijk leesbaar | Controleer ook zonder JavaScript de nummers en de links | browser_annotation_contents_check.cjs | MET-470 |
| Onderzoeker, Diagnostiek en Kenmerken | Wijzig Kenmerken in Klinische kenmerken op niveau 1 | De inhoudsopgave, bouwpagina en Review gebruiken het nieuwe pad. De brontekst blijft Kenmerken | Verouderde basis of omgekeerde ankers geeft 409. Correct bevestigen geeft 303 en opent dezelfde bron | test_confirmed_document_structure_postgres.py | MET-470 |
| Onderzoeker, open hoofdstuk | Klap de lijst in en uit, volg een kop en keer terug vanuit de controle | Controleer focus op de gekozen kop, document, blok en tekstgrenzen | Terugnavigeren mag geen nieuwe ronde of bouw starten | browser_annotation_document_check.cjs | MET-469 |
| Onderzoeker, lange tekst | Lees verder, open de inhoudsopgave, laad eerdere blokken | Vergelijk de exacte blokvolgorde met het bronvenster | Eerdere tekst laden haalt geen volgend venster op. Lezen maakt geen oude selectie actief | browser_annotation_reading_check.cjs | MET-472 |
| Onderzoeker, actieve tekstselectie | Gebruik pijl links/rechts, Home, End en Shift. Open het keuzemenu en sluit met Escape | Controleer begin en einde van de selectie en terugkeer naar de tekst | Vergelijk toetsenbord en aanraking nog met deelnemers | src/vorming/human_annotation_editor.js in de repository | MET-472, MET-483 |
| Onderzoeker, onbevestigde D1–D3 | Zoek per veld of met Alles zoeken. Wijs zelf aan, accepteer meerdere passages, vervang, verwerp of verwijder | Lees de rollen en revisies per veld terug. Controleer apart Niet vermeld in de bron | Een lege zoekuitkomst of storing is geen bevestigde afwezigheid. De volledige bedieningsproef voor alle drie situaties staat open | test_annotation_document_context_postgres.py, test_annotation_document_search.py en browser_annotation_document_context_check.cjs | MET-471 |

### AC2 · Kaart, correctie en hergebruik

Alle onderstaande taken beginnen met een onderzoeker die de bron mag bewerken.
Controleer per bereik blok-ID, begin, einde, letterlijk citaat, rol en gekozen
taakcodes. K02 en K03 delen een rol maar blijven verschillende taken. Eén
passage kan tegelijk meer dan één functie vervullen.

| Begin | Bediening | Te bewaren resultaat | Foutpad en vervolg | Proef | Ticket |
| --- | --- | --- | --- | --- | --- |
| Eén geselecteerde zin | Kies aanbeveling, voeg een tweede zin toe, verwijder de eerste en zet die terug | Eén kaart met dezelfde doelgroep en adviesrichting, in bronvolgorde | Open vanuit de lijst en de bronmarkering. Beide moeten naar dezelfde kaart leiden | browser_recommendation_check.cjs | MET-473, MET-479 |
| Huidletsel met omschrijving | Verwijder en herstel de omschrijving | Begrip en omschrijving verwijzen naar hun eigen blok. K11 blijft behouden | Houd de kaart onvolledig tot de omschrijving terug is | browser_definition_check.cjs | MET-474 |
| Kennisbevinding met REPOS | Koppel scoreduiding en onderscheid pijn van slaap | Instrument en duiding horen bij elkaar. Pijn heeft K12, K10 en K13. Slaap heeft uitsluitend een eigen K12 op een andere kaart | Controleer een misleidend sterktelabel en verwissel geen uitkomsten | browser_finding_check.cjs en test_annotation_finding_contract.py, eerder bewijs MET-466 | MET-474 |
| Kaart met geraadpleegde documentvelden | Neem één setting over en wijk lokaal af voor een andere rol | Document, afwijkende kaart en andere kaarten behouden hun eigen revisies | Weiger een verouderde of verzonnen verwijzing. Lees de opgeslagen context opnieuw uit | test_annotation_document_context_build.py | MET-475 |
| Aanbeveling met handwerk | Zoek een ontbrekende aanvulling, kies een voorstel of wijs de passage handmatig aan | Vergelijk citaat en taak met de aangeboden bron. Bewaar ander handwerk | Toets passende, misleidende en ontbrekende tekst. Na wijziging van de uitspraak vervallen oude voorstellen | test_annotation_field_search.py en browser_card_application_check.cjs | MET-476 |
| Dezelfde passage in verschillende rollen | Koppel voorwaarde en onderbouwing. Kies rationale en overwegingen | K04, K08 en K09 blijven afzonderlijk herkenbaar na bouwen | Een ongeldige combinatie mag geen bevestigde kaart opleveren | test_annotation_task_bindings.py | MET-474 |
| Twee kaarten met gedeeld bewijs | Deel gericht, vervang de gedeelde versie en ontkoppel lokaal | Vergelijk de betrokken versies en de overblijvende verwijzingen na herbouw | Controleer dat een lokale wijziging geen andere kaart overschrijft | test_annotation_sharing_postgres.py | MET-477 |
| Concept met onafgemaakte selectie | Pauzeer, herstart en hervat. Bevestig nadat de selectie verwerkt is | De tijdelijke selectie blijft apart van de opgeslagen bereiken | Gereed melden met een open selectie wordt geweigerd. Corrigeer op dezelfde kaart | test_human_annotation_postgres.py | MET-478 |
| Opgeslagen kaart en twee gelijke alinea’s | Heropen de kaart en vergelijk de posities | Kaart-ID, beide blokken en de volgorde zijn gelijk aan de invoer | Een onbekende status laat generatie en opgeslagen kaarten ongewijzigd | test_annotation_baseline_467.py | MET-478 |
| Geopende kaart met Nox | Vraag hulp, bekijk een voorstel en bevestig of laat het staan | Controleer vóór en na bevestiging welke velden en revisies veranderden | Een verouderd voorstel mag geen nieuwer handwerk overschrijven | test_nox_annotate.py en browser_nox_annotate.cjs | MET-483 |

### AC3 · Van opgeslagen selectie naar bouwresultaat

| Begin en rol | Handeling | Controle | Foutpad en vervolg | Proef | Ticket |
| --- | --- | --- | --- | --- | --- |
| Onderzoeker, opgeslagen begrip en aanbeveling | Open vanuit de opgeslagen lijst, sluit de kaart en hervat een onafgemaakte correctie | De lijst en de kaart verwijzen naar dezelfde annotatie. Controleer type en status | Na een verloren antwoord gebruikt opnieuw opslaan dezelfde opdracht-ID. De generatie mag niet nogmaals stijgen | browser_saved_annotations_check.cjs | MET-478, MET-479 |
| Onderzoeker, oude kaart | Open vanuit historie en zet om via concept naar gereed | Bewaar het citaat. Controleer beide revisiestappen en de nieuwe kaartvorm | Een ingetrokken kaart blijft ingetrokken bij heropenen | browser_card_old_format_check.cjs | MET-479 |
| Benoemde beoordelaar | Open bronvenster, zoekresultaat, opgeslagen kaarten en kaartgegevens | Controleer 200 en no-store | Trek de rol in. Dezelfde vier verzoeken geven 403 zonder brontekst | test_human_annotation_postgres.py | MET-479 |
| Onderzoeker, twee tabbladen | Start selectiecontrole terwijl het andere tabblad een concept opslaat | Open de actuele selectie. De oorspronkelijke kaart blijft bewerkbaar | De oude controle kan niet afronden. Volg het open punt terug naar de kaart | browser_annotation_document_check.cjs | MET-480 |
| Onderzoeker, Algemeen en Diagnostiek | Kies selectie of volledig document. Controleer bij volledig beide secties | Bewaar de gekozen omvang en uitsluitend toepasselijke sectiebevestigingen | Open punten blokkeren afronding. Controleer na wijziging de geraakte sectie opnieuw | test_annotation_section_coverage_postgres.py en test_annotation_document_check_postgres.py | MET-481 |
| Onbevoegde beoordelaar | Probeer een controleronde te starten of een andere poging te lezen | De ronde en de bouwgegevens blijven afgeschermd | Weigering mag geen bouwopdracht starten | test_annotation_document_check_postgres.py en test_annotation_build_status_postgres.py | MET-481 |
| Onderzoeker, complete controle | Bevestig dezelfde bouw gelijktijdig vanuit twee instanties | Beide antwoorden wijzen naar één vastgelegde selectie en één poging | Een verouderd overzicht wordt geweigerd. Controleer de huidige selectie opnieuw | test_annotation_document_check_postgres.py | MET-481 |
| Onderzoeker, actieve bouw | Laat één statusverzoek mislukken met 503 en vernieuw | De melding over tijdelijk mislukte verversing blijft te onderscheiden van een mislukte bouw | Controleer na herstel beide koppelingen met de gebouwde objecten | browser_saved_annotations_check.cjs | MET-482 |
| Onderzoeker, bouwpagina | Volg document en poging van wachten via bezig tot resultaat | Controleer actieve stappen en tijd. Na succes zijn vier stappen afgerond | Een verlopen poging toont de technische stop zonder succesclaim. Volg de drie herstelstappen hierboven | test_annotation_build_status_postgres.py en browser_human_build_recovery_check.cjs | MET-482 |
| Beoordelaar, geslaagde bouw | Open het gebouwde object in Review | Vergelijk het gecorrigeerde pad, de uitspraak en de herkomst met de gekozen kaart | Ongekozen begeleidende tekst blijft in de bron. Publicatie blijft geblokkeerd tot de vereiste beoordeling | test_confirmed_document_structure_postgres.py en test_annotation_document_check_postgres.py | MET-482, MET-484 |

## AC4 · Technische leesproef

De Chromium-proef in [browser_annotation_reading_check.cjs](../../tests/browser_annotation_reading_check.cjs)
controleert een lange bron op laptop- en telefoonbreedte. Bij verder lezen
blijven de blokken in bronvolgorde en maakt een oude selectie geen nieuwe
kaart. Eerdere tekst laden haalt geen volgend venster op.

## Verplichte deelnemersmeting vóór afronding van MET-467

**Open.** Er zijn nog geen deelnemerwaarnemingen voor deze nulmeting.
De geautomatiseerde browserduur is geen taakduur. De vensters van 1440 en
390 pixels zijn simulaties. Toets echt toetsenbordgebruik en aanraking apart.

Gebruik [het meetblad](1833-deelnemers.csv) met één rij per deelnemercode,
apparaat, invoervorm en taak. Noteer bronversie, schermmaat, vergroting,
browser, eventuele hulp en storingen. Meet vanaf het voorlezen van de taak
tot het gecontroleerde resultaat of de afbreking. Tel een klik, tik of
toetscombinatie als één handeling. Registreer terugzoeken, verkeerde koppelingen,
herstel en uitval afzonderlijk. Laat ontbrekende cijfers leeg. Gebruik nul
alleen voor waargenomen afwezigheid. Rapporteer per taak het aantal unieke
deelnemers en het aantal voltooide en afgebroken pogingen.

1. Vind Kenmerken, controleer de bron en keer terug naar dezelfde plek.
2. Breid een uitspraak uit met een niet-aangrenzende zin. Heropen de kaart.
3. Herstel een verwijderde omschrijving en controleer beide vindplaatsen.
4. Los een open sectie op, bevestig één bouw en vind hetzelfde object in Review.

Bewaar voor en na dezelfde schermen met uitsluitend proefgegevens. Vergelijk
daarnaast de opgeslagen waarden. Blijf per vervolgopdracht de aantoonbaar
werkende bediening gebruiken tot de vergelijking hetzelfde resultaat oplevert.
