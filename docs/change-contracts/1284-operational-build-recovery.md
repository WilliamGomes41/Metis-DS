# Technisch herstel van een bouwopdracht

- Change class: B
- Rewrite risk: none
- Touches lifecycle invariants: no

## Belofte

Bij een definitieve bouwstop wijst de kernel één actuele herstelactie per doel toe. Bij een technische fout krijgt de aangewezen beheerder in Mijn werk dezelfde herstelactie als in Bouwopdrachten. Zodra de oorzaak is opgelost, kan beheer de actie overdragen aan een bevoegde behandelaar voor dezelfde werkrevisie. Bij ontbrekende of ingetrokken inhoudelijke bevoegdheid krijgt de achtervang de hertoewijzing. Een geldige overdracht van een worker behoudt dezelfde poging.

## Besluiten (GO projectlead, datum)

Op 5 december 2026 gaf de projectlead akkoord om twee expliciet aangewezen, actieve Metis-accounts te gebruiken voor technisch beheer en achtervang. De aangewezen accounts lezen alleen herstelmetadata via deze beheerroute. De reguliere inhoudsrechten en het bestaande publishercommando voor eenmalig herstel blijven bevoegdheidsgrenzen. Het besluit staat bij [GitHub #1284](https://github.com/WilliamGomes41/Metis-DS/issues/1284) en [MET-195](https://linear.app/metis-phoenix/issue/MET-195).

## Gedrag en opslag

De bestaande document- en poginglocks bewaken de definitieve stop door zowel worker als scanner. Stap en oorzaak worden alleen vastgelegd wanneer de worker een concrete fase of begrensde foutcode kan aanwijzen. Er is één actuele actie per bewezen doel en werkrevisie. Het opent geen andere bron- of reviewroute voor beheer. Bij verouderde invoer kan één bewezen gewijzigde kaart worden aangewezen. Bij verschillende gewijzigde kaarten gebruikt de actie de actuele Documentcontrole.

Een overdracht registreert tijd, vertrekkende en ontvangende account en handelende beheerder in dezelfde poging. De kernel hercontroleert publicatiestatus, actuele actie en de bevoegdheid van de ontvanger. De eerdere annotaties en beoordeling blijven bewaard. Een geslaagde bouw sluit de herstelactie. Bij een verbruikte bouwlimiet gebruikt een bevoegde publisher de bestaande eenmalige, revisiegebonden autorisatie. De gebruikelijke expliciete reservering verbruikt die autorisatie.

## Inrichting en bewijs

- Stel `METIS_BUILD_RECOVERY_PRIMARY_ACCOUNT_ID` en `METIS_BUILD_RECOVERY_BACKUP_ACCOUNT_ID` in op twee verschillende, actieve Metis-account-ID's.
- Laat de externe operationele bewaking `GET /health/build-recovery` volgen. Deze route geeft alleen 200 met twee geldige accounts en een bereikbare workflowdatabase. Behandel 503, verbindingsfalen en timeout als onbeschikbaar. Het bestaande `/health` behoudt zijn betekenis voor releaseverificatie.
- Stel vóór ingebruikname het bestaande incidentkanaal in en bewijs met een uitvalproef dat het alarm de achtervang bereikt. Verifieer na herstel dat de bestaande dispatcher dezelfde nog geldige poging hervat of een aantoonbaar verlopen poging definitief stopt en toewijst.
- PostgreSQL- en Chromium-proeven toetsen stop en overdracht, actuele bevoegdheid, werkrevisie, bouwlimiet en teamrollen. De browsertest bevat telefoonbreedte voor de stopmelding en desktopbreedte voor het beheerformulier.
