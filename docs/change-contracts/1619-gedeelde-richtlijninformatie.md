# Gedeelde informatie bij een richtlijn

[MET-308](https://linear.app/metis-phoenix/issue/MET-308) · P-MET-12 · GitHub #1619

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no

## Werkwijze voor de annotator

1. Open de richtlijn zoals gewoonlijk. Het ingestprofiel bepaalt of **Gedeelde richtlijninformatie** op de kaart verschijnt.
2. Gebruik **Lege velden zoeken** of zoek per veld. Je kunt ook **Tekst aanwijzen** kiezen, in de bron selecteren en in het bestaande menu aangeven waarvoor de passage geldt.
3. Controleer de vindplaats. Accepteer een voorstel met **+** of wijs het af met **−**. Laat een veld leeg als de bron er niets over zegt. Mislukt het zoeken, probeer alleen dat veld opnieuw. De andere antwoorden blijven beschikbaar.
4. Selecteer een uitspraak. Beslis op de kaart welke opgeslagen richtlijnpassages erbij horen. Bij een richtlijn voor thuiszorg en verpleeghuis kun je bijvoorbeeld alleen het verpleeghuis overnemen. Als beide omgevingen samen in één zin staan, wijs dan zelf de precieze beperking aan.
5. Sla de kaart op en controleer de passage via de bronmarkering of de opgeslagen annotaties. Een latere wijziging aan de gedeelde informatie laat bestaande kaartversies intact.

| Veld | Waarop letten | Rol op de kaart |
|---|---|---|
| Doelpopulatie | Patiënten of andere zorgontvangers. Controleer of de tekst de lezers of studiedeelnemers beschrijft. | `population` |
| Setting | Het zorgdomein voor de hele richtlijn. Ook een expliciet domeinonafhankelijke formulering telt. | `scope` |
| Algemene uitsluitingen | Behoud de ontkenning. Uitzonderingen op één uitspraak blijven bij die kaart. | `exception` |

## Gegevens en bewerking

De [bestaande annotatieset](../architecture/operational-document-inputs-950.md) bepaalt bron, werkrevisie, extractie en normalisatie. De browser bewaart alleen de huidige selectie, nog onbeantwoorde voorstellen en nog te versturen wijzigingen. De kern controleert de bevoegdheid en bewaart de bevestigde gegevens in PostgreSQL.

| Handeling | Bestaande grens en wijziging | Tegenproef |
|---|---|---|
| Openen en lezen | `GET /annotations/document-context` leest de laatste versie per veld en reconstrueert de tekst uit blok en exacte codepuntposities. | Een handreiking houdt de eigen kaart. Bij openen vindt geen modeloproep plaats. |
| Zoeken | `POST /annotations/document-context/search` behandelt één veld. De kaart kan de drie taken tegelijk starten. Een vaste regel of één modelantwoord met verwijzingen naar aangeleverde passages levert een voorstel. De zoekactie schrijft geen annotatie. | Vertraag de doelpopulatie, laat de setting mislukken en accepteer de uitsluiting. Een inmiddels ingevuld veld verwerpt het oude antwoord. |
| Bevestigen | `POST /annotations/document-context` schrijft onder de bestaande documentlock één veldversie, inclusief actor, tijdstip, teksthash en opdracht-ID. Versie nul betekent dat het veld nog nooit is opgeslagen. Een lege nieuwe versie trekt alleen de voorstellen voor dat veld in. | Dezelfde opdracht herhalen geeft hetzelfde resultaat. Een afwijkende herhaling, verlopen revisie of afgebroken transactie laat de vorige versie intact. |
| Koppelen | `human_annotation_v1.save` valideert versie, positie en rol binnen de kaarttransactie. `document_links` bevat het besluit. Alleen aanvaarde ankers staan in `ranges`. Een bestaande beslissing blijft aan de gekozen versie gebonden. | Een andere kaart mag geen verouderd voorstel toevoegen. Een weigering en aanvaarding van dezelfde positie en rol kunnen niet samengaan. |
| Bouwen | De bestaande Documentcontrole en deterministische materialisatie gebruiken de opgeslagen kaart. De annotatie-ID, revisie en payloadhash verwijzen naar de gebruikte besluiten. | Wijzig de beschikbare settings na opslag en controleer de context van beide gebouwde objecten na herstart. |

## Compatibiliteit en bewijs

Migratie 050 voegt de veldhistorie toe bij `workflow.annotation_sets`. Bestaande kaarten zonder koppelingen blijven leesbaar. Een ouder formulier dat opgeslagen koppelingen zou verliezen, krijgt een conflict. Herstel van een archief met vormingsversie 8 begint met een lege veldhistorie. Versie 9 controleert de historie en de verwijzingen bij herstel. Bewaar bij terugzetten de tabel en alle versies. Gebruik voor herstel van nieuw werk een lezer die versie 9 ondersteunt.

De gerichte proeven staan in `tests/test_annotation_document_search.py`, `tests/test_annotation_document_context_postgres.py`, `tests/test_annotation_document_context_build.py` en `tests/browser_annotation_document_context_check.cjs`. De nulmeting gebruikt basiscommit `2e71ba9837e86826e7877e0fe5fb7a2a38fa8dce`. De verwachtingen voor zestien velden zijn vóór de wijziging vastgelegd en daarna door William beoordeeld. De vergelijking met de gewijzigde route betreft hier uitsluitend de drie documentvelden. Gesimuleerde modelantwoorden bewijzen de verwerking van voorstellen. De kwaliteit van een echt model blijft onbeoordeeld.

De bestaande opdrachten voor het type en de toepassing op de afzonderlijke kaart vallen onder de vervolgwerkpakketten. Deze wijziging verleent geen review-, publicatie- of uitrolbevoegdheid.
