# Slice 2 · Los sterktelabel als bronbewijs

Change class: A. Rewrite risk: none.

Onderdeel van #1293 en MET-199. De oorspronkelijke Smetten-reproductie hield
`Sterk – voor` open na definitieve goedkeuring van de aanbeveling. T10 nam
brongebonden context mee en liet de afzonderlijke sterktebinding buiten
beschouwing.

## Levenscyclus van de werkrevisie

Vorming of Bouw bindt het label met de bestaande sterktebinder. Review bevestigt
de sterkte en de actuele versie volgens de bestaande beleidseisen. Bij het
uitlezen sluit T10 een v2-bronrecord voor één los label als gekoppeld bronbewijs
wanneer de letterlijke passage en de bevestigde labelbinding hetzelfde enkele
tekenbereik in dezelfde bronversie aanwijzen. Witruimte rond de cue mag
verschillen. Het bronbereik wordt opnieuw gecontroleerd in de bewaarde bron.
Het besluit en de exacte goedkeuringsbindings blijven leidend. Bronreparatie,
expliciete menselijke bronafhandeling en bestaand contextbewijs houden voorrang.
Identieke tekst op een andere bronpositie levert geen afhandeling op.

Vorming, Review, exports en de bestaande publicatiecontrole gebruiken dezelfde
T10-uitkomst. Geen gebruikersroute wisselt van eigenaar. Uitlezen schrijft geen
nieuwe bron- of reviewbesluiten. Bronbestanden, opgeslagen besluiten,
werkrevisies, historische releases en het publicatieregister behouden hun
bestaande autoriteit. Er komt geen nieuwe permissie of schemawijziging.

## Bestaande compacte Review-kaarten

Compacte Review-kaarten bewaren alleen de gecontroleerde posities. Ze
rekenen actuele goedkeuring en bronafhandeling bij het lezen uit. Kaarten die
de aangevulde gegevens missen blijven leesbaar en behandelen het losse label
conservatief. De volledige bronlezing kan de bestaande geldige binding direct
toetsen. Voor getroffen kaarten in compacte leesmodus voert beheer bij
vrijgave de bestaande opdracht `python scripts/prepare_review_cards.py
--snapshot <snapshot_id>` uit, gevolgd door dezelfde opdracht met `--check`
toegevoegd. Vergelijk daarna het bronrecord in Review en Publiceren. De
voorbereiding gebruikt de bestaande controle op concurrente wijzigingen en
raakt alleen de afgeleide kaartgegevens. Bij terugdraaien van de code kan de
vorige kaartlezer de aanvullende velden negeren.

## Bewijs

De synthetische Smetten-proef controleert een los label in hetzelfde en in
een aansluitend bronblok. De PostgreSQL-proef doorloopt inleveren, vorming
en goedkeuring met de bestaande opdrachten, vergelijkt Review en Publiceren
na herstart en herbereidt een oudere compacte kaart. Andere bronposities,
ontbrekend of beschadigd bewijs, gemengde passages, oude versies, expliciete
bronafhandeling en onvolledige beoordelingen houden hun open of
herstelbare afhandeling.
