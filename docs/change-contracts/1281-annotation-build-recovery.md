# Herstel na een inhoudelijke bouwstop

- Change class: B
- Rewrite risk: none
- Touches lifecycle invariants: no

## Belofte

Een definitieve bouwstop met een bewezen kaart- of sectiedoel bewaart de reden en behandelaar in de bestaande poging. Bouwopdrachten en Mijn werk openen voor de behandelaar het bestaande doel. De reviewkaart toont bij een opgeslagen kaartcorrectie de concrete blokkade wanneer die beschikbaar is. Goedkeuren blijft geblokkeerd tot de bouw slaagt. Na herstel kan de benoemde reviewer de actuele versie van hetzelfde KO openen.

## Besluiten (GO projectlead, datum)

Op 5 december 2026 gaf de projectlead akkoord om inhoudelijk herstel toe te wijzen aan de nog bevoegde researcher die Documentcontrole opende. Voor een opgeslagen reviewcorrectie krijgt de actuele auteur de actie als die nog benoemde en bevoegde reviewer is. Operationele afhandeling en ontbrekende behandelaars volgen in slice 3. Zie [GitHub #1281](https://github.com/WilliamGomes41/Metis-DS/issues/1281) en [MET-193](https://linear.app/metis-phoenix/issue/MET-193).

## Bewijs

De bestaande documentlock en workerclaim bewaken de terminale schrijftransactie. De leesprojectie kiest per doel de laatste herstelactie na de laatste geslaagde poging binnen de actuele werkrevisie. Eerdere pogingen zonder herstelgegevens worden gewoon gelezen. PostgreSQL- en Chromium-proeven controleren de toewijzing, doelnavigatie, goedkeuringsblokkade en geslaagde herbouw.
