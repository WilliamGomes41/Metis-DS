# Slice 3 · Goedgekeurde kennisobjecten naar Publiceren

Onderdeel van #1293 en MET-199.

Change class: B. Rewrite risk: none.

Publiceren toont per geselecteerde documentversie de definitief goedgekeurde
kennisobjectversies. Review houdt open beoordelingen en correcties zichtbaar.
De knop om een documentversie te openen blijft een compacte leesingang.

| Ingang | Uitkomst |
| --- | --- |
| `GET /publish` | Kies een documentversie met **Bekijk kennisobjecten**. Het overzicht gebruikt dezelfde compacte documentkaarten en releasegegevens. |
| `GET /publish?document=…` | Toon de huidige goedgekeurde objecten met hun exacte versie. Toon de bestaande voorwaarden op documentniveau en wijs de vervolgactie aan. |
| `GET /review?document=…&task=inventory` | Laat definitief goedgekeurde objecten buiten de werklijst. Open tweede beoordelingen, verouderde beslissingen, bronafhandeling en herstel houden hun bestaande routing. |
| Gerichte bron-, beoordelings- en graaflinks | Behoud document- en object-ID waar er een concrete taak is. Publishers zonder reviewtoewijzing zien dat de actie bij een toegewezen reviewer ligt. |
| Rechtstreekse Review-links naar een passage | Raadplegen blijft mogelijk via de bestaande route en rechten. Het eerdere besluit blijft auditbewijs. |

De KO-projectie bepaalt of een eindbesluit geldig en actueel is. Publiceren
gebruikt de rijen uit de bestaande gereedheidsprojectie. Review gebruikt
dezelfde KO-toets naast taakroutering. De vereiste graafbeoordeling blijft
een aparte voorwaarde voor een beslisboom. De detailpagina toetst alleen de
gekozen snapshot. Bronnen, reviewbesluiten, publicatiebevoegdheden, bestaande
schrijfcommando's en serving volgen hun gezaghebbende contracten.

De ketenproef doorloopt annotatie, Bouw, Review en Publiceren met PostgreSQL
en herleest dezelfde documentversie na een herstart. Een tweede proef
controleert dat bij een vereiste tweede beoordeling één besluit onvoldoende
is, en dat broncorrectie verouderde besluiten niet opnieuw laat meetellen.
Controleer ook de selectie via het toetsenbord en de weergave op 1440, 390
en 320 pixels. De gecombineerde Smetten-proef met los sterktelabel gebruikt
beide branches zolang slice 2 openstaat.
