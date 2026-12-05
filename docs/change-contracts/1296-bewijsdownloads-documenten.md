# Slice 1 · Bewijsdownloads bij de documentversie

Change class: B. Rewrite risk: none.

Onderdeel van #1293 en MET-199. Gebruikers openen verwerkingsbewijs bij de
geselecteerde versie in Documenten. Publicatiebewijs is bereikbaar bij dezelfde
versie in Publiceren. De afzonderlijke HTML-pagina met het algemene oordeel
verdwijnt.

| Ingang vóór | Bestemming na |
| --- | --- |
| Documentdiagnose-links in Documenten, Review, Vorming, Inzicht en Mijn werk | Documenten focust op de exacte snapshot. Inhoudelijke acties behouden hun bestaande ingang bij Vorming of Review. |
| Verwerkingspoging kiezen, zoeken op verzoek-ID en downloadlinks | Bewijs bij de documentversie. Dezelfde selectie-owner en downloadroutes behouden formaat en autorisatie. |
| Weergavecontrole, teruglink vanuit rapport en oud bladwijzeradres | Documenten, met behoud van document, poging, geldig verzoek-ID en relevante ankercontext. Het oude HTML-adres is een verwijzing. |
| Publicatiebewijs | Publiceren, via de bestaande JSON-route voor publishers. |

Documenten gebruikt voor verwerkingsbewijs de bestaande bronselectie-autorisatie.
Alleen een toegewezen reviewer ziet de passage- en detaildiagnostiek, het
verwerkingsbewijs en de weergavecontrole. De exporthandlers blijven
gezaghebbend voor downloadrechten. Een publisher zonder verwerkingsrechten ziet
geen verwerkingsbewijs. Geen nieuwe opslag, mutaties of publicatierechten.

Verifieer de rolgrenzen, selectie van een concrete poging, terugnavigatie,
inactieve oude HTML-weergave en het uitblijven van wijzigingen aan opgeslagen
werk bij lezen. De browserproef controleert Documenten en de oude bladwijzer op
desktop en mobiel. Rollback van de code herstelt het vorige presentatiescherm
en zijn links. De bestaande export- en bewijsdata vereisen geen migratie.

De inventaris uit #1295 geeft voor deze slice in `src/`: 20 → 1 verwijzingen
naar de oude HTML-ingang (alleen de redirect), 7 → 0 oude labels, en
2 → 2 publicatie- en 3 → 3 intrekkingsverwijzingen op documentniveau. Alle
bestaande exporthandlers blijven bereikbaar. De browserlinks in
`assets/brand/care-companion.js` zijn ook omgezet.

De laatste gerichte proef omvatte 59 PostgreSQL-, karakterisatie- en
browsertests. Die bevestigden de document- en pogingselectie, exportrechten,
weergavecontrole, terugkeer naar Vorming bij bronherstel en het uitblijven van
duurzame wijzigingen door de bewijsweergave. Alle 59 slaagden. Volledige
regressieverificatie volgt via CI.
