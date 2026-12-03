# Annotatiekaart: mens kiest de uitspraak, kaart sluiten met icoon

Change class: B  
Rewrite risk: none  
Touches lifecycle invariants: no

Issues: #1254 (F1), #1255 (F2), besluit B1 uit #1253.

## Belofte

- Een nieuwe kaart opent direct klaar voor de eigen selectie van de annotator. Metis stelt geen uitspraak voor.
- Een opgeslagen kaart sluit met een exit-icoon.
- De kaartacties hebben geen aparte snelkoppeling "Nieuwe annotatie" meer.

Handmatig annoteren werkt precies zoals eerst.

## Wat verdwijnt

| Onderdeel | Plaats |
|---|---|
| Voorstelblok met Overnemen en Zelf selecteren | `human_annotation_ui_v1.py`, `requestOffer`/`dismissOffer` in `human_annotation_editor.js` |
| +-knoppen per rij op een overgenomen kaart | `adoptedCard` in `human_annotation_editor.js` |
| Route `POST /annotations/passage-offer` | `human_annotation_ui_v1.py` |
| Leesbewerking die het model om een uitspraak vroeg | `src/vorming/human_annotation_passage_offer.py` |
| Snelkoppeling "Nieuwe annotatie" | `#annotation-new-card` in de kaartacties |

**Wat blijft:**
- het selectiemenu naast de bronselectie;
- de − per regel;
- de +/− bij contextvoorstellen (`answerProposal`);
- `/annotations/suggest`;
- de gewone opslag.

"Sluit kaart" in de kaartacties wordt een icoonknop van 44×44 px. De bestemming blijft `cardReturn()`, en de toegankelijke naam en de tooltip blijven "Sluit kaart". De alleen-lezen pagina voor historische annotaties is ongewijzigd.

## Domein

- **Stateless.** De verwijderde route las alleen en schreef niets. Er verandert geen durable state, migratie, autoriteit of lifecycle.
- **Eén kandidaatmaker:** die regel (`docs/agents/abstraction-boundaries.md`) blijft ongemoeid.
- **Opslaan:** annotaties worden alleen nog via `POST /annotations/api` opgeslagen, net als voorheen.

## Besluiten (GO projectlead, 2026-12-03)

- **F1 en F2:** uitvoeren zoals beschreven in #1254 en #1255.
- **B1:** "Nieuwe annotatie" weghalen.
  - Na het opslaan geeft "Opslaan en naar volgend kennisobject" al een lege kaart.
  - Een opgeslagen kaart sluit met het exit-icoon terug naar de plek waar hij geopend is.
  - Er verdwijnt geen data of functie.

## Bewijs

- **`tests/browser_card_actions_check.cjs` (Chromium, echte HTTP en PostgreSQL)** controleert:
  - dat er geen request naar `/annotations/passage-offer` gaat bij openen, opslaan en sluiten;
  - dat er geen voorstelblok, Overnemen of "Nieuwe annotatie" is;
  - dat handmatig opslaan alleen de kern bewaart;
  - dat het exit-icoon minstens 44×44 px is, zonder horizontale scroll, op 375, 768, 1024 en 1440 px;
  - dat de toetsenbordfocus zichtbaar is en de kaart via het icoon sluit.
- **Browserchecks die op Overnemen wachtten,** wachten nu op de lege kaart:
  - `browser_annotation_reading_check.cjs`;
  - `browser_annotation_script_cache.cjs`;
  - `browser_source_first_card_check.cjs`.
- **De bestaande checks** op de naam "Sluit kaart" blijven ongewijzigd groen.
- **Opgeruimde tests:**
  - `test_one_source_offer.py` vervalt, samen met de verwijderde module;
  - `test_annotation_bounded_interactions.py` verliest alleen de passage-variant;
  - de route is verwijderd uit `routes.json`.
