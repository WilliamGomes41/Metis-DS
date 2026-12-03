# Annotatiekaart: mens kiest de uitspraak, kaart sluiten en verwijderen met icoon

Change class: B  
Rewrite risk: none  
Touches lifecycle invariants: no

Issues: #1254 (F1), #1255 (F2), #1256 (F3), #1257 (F4), #1258 (F5), besluiten B1 tot en met B5 uit #1253.

## Belofte

- Een nieuwe kaart opent direct klaar voor de eigen selectie van de annotator. Metis stelt geen uitspraak voor.
- Een opgeslagen kaart sluit met een exit-icoon.
- De kaartacties hebben geen aparte snelkoppeling "Nieuwe annotatie" meer.
- De annotator kan een kaart verwijderen met een prullenbak, na één bevestiging in de kaart zelf.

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

## F3: prullenbak (#1256)

De prullenbak staat naast het exit-icoon. Hij verschijnt zodra de kaart iets bevat: een opgeslagen versie, een uitspraak of een selectie. Er komt geen nieuw domeingedrag bij: hij roept het bestaande `discardObject()` aan.

| Kaart | Na bevestigen |
|---|---|
| Opgeslagen (draft, ready, uncertain of alleen een opgeslagen selectie) | Eén gewone save met status `withdrawn`, en daarna een lege kaart |
| Nooit opgeslagen | De kaart wordt leeggemaakt, er wordt niets geschreven |
| Gebouwd kennisobject | Geen prullenbak (B2). De kernel weigert terugnemen al (`annotation_replacement_required`) |

**De bevestiging** staat in de knoppenrij: "Kaart verwijderen?" met Verwijderen en Annuleren.
- Annuleren krijgt de focus, en Escape annuleert.
- Annuleren schrijft niets en zet de focus terug op de prullenbak.
- Zolang de vraag open staat, zijn Opslaan en Sluit kaart verborgen.

```text
Domain entity/aggregate: HumanAnnotation (workflow.annotation_heads / annotation_versions)
Invariant(s):            versies zijn append-only; een gebouwd object wordt niet teruggenomen
Durable state before:    head revision n, status draft | ready | uncertain
Durable state after:     head revision n+1, status withdrawn; versie n blijft bewaard
Transaction boundary:    de bestaande save-transactie (versie + head + annotation_commands)
Failure/recovery result: revision n blijft de head; de kaart toont "Opslaan opnieuw proberen"
Duplicate execution:     zelfde command_id → zelfde resultaat
Concurrency result:      expected_revision; een conflict geeft de bestaande conflictweergave
Audit/evidence:          de withdrawn-versie met author_id
```

## F4: geen aparte knop voor het oude opslagformaat (#1257)

Een kaart van vóór migratie 042 (`required_links` of `required_for_meaning` in de payload) gaf in de check de bevinding `annotation_historical_format`. Daardoor stond de gewone opslagknop uit, en kon alleen de knop "Gecontroleerde selectie opnieuw opslaan" haar omzetten.

**Wat er verandert:**
- De aparte knop verdwijnt.
- `annotation_historical_format` blokkeert de gewone opslagknop niet meer.
- `finishCurrent()` slaat zo'n kaart eerst opnieuw op in het huidige formaat (één gewone save), controleert haar opnieuw en rondt haar daarna af zoals elke kaart.
- De melding wordt: "Deze annotatie heeft een oud opslagformaat. Controleer de selectie en sla de kaart op; Metis zet haar dan om."

**Wat blijft:** een kaart in het oude formaat met inhoudelijke keuzes (`annotation_historical_read_only`) blijft alleen-lezen. De kernel en de databasegrens (de guard van migratie 042) blijven ongewijzigd.

**Een niet gedane telling:** hoeveel kaarten in productie nog het oude formaat hebben, is niet geteld. Deze uitvoering werkt bij 0 en bij meer dan 0, dus de telling is voor de werking niet nodig.


- **F1, F2 en B1 zijn stateless.** De verwijderde route las alleen en schreef niets.
- **F3 schrijft alleen via de bestaande opslag**, met de bestaande status `withdrawn`. Er verandert geen migratie, autoriteit of publicatielifecycle.
- **Eén kandidaatmaker:** die regel (`docs/agents/abstraction-boundaries.md`) blijft ongemoeid.
- **Opslaan:** annotaties worden alleen nog via `POST /annotations/api` opgeslagen, net als voorheen.

## F5: Toepassing automatisch invullen (#1258)

Nadat de annotator zelf een uitspraak heeft geselecteerd, staat onder de kop Toepassing de knop **"Toepassing automatisch invullen"**. Handmatig selecteren via het menu naast de bron blijft precies zoals het was. De knop is een extra keuze.

**Wat de knop doet:**
- Metis stelt per rij letterlijke bronbereiken voor: Voor wie, In welke situatie, Onder welke voorwaarde, Uitzondering, Aanvullende context en Onderbouwing.
- De voorstellen komen alleen uit de sectie van de uitspraak: maximaal drie blokken ervoor en de blokken erna.
- `human_annotation_application_proposal_v1.bind` houdt een citaat alleen als het precies één keer letterlijk in het opgegeven blok staat, en niets overlapt dat al op de kaart staat of al is voorgesteld. Verzonnen, dubbelzinnige of overlappende citaten en de uitspraak zelf vallen weg.
- **Op de kaart** staat elk voorstel als "Voorstel van Metis", met + (overnemen) en − (afwijzen). Daarboven staan "Alles accepteren" en "Weigeren" (B3).
- **Pas als de annotator een voorstel overneemt**, bindt `bindRange` het en slaat de gewone opslag het op. Weigeren schrijft niets.

**Domein:** de voorstelbewerking is stateless en schrijft niets. Tijdens de aanroep van het model is er geen databasetransactie open. Er komt geen nieuwe schrijver, status of tabel bij, en het model maakt nooit een kandidaat.

**B5, meten:** de telemetrie legt `annotation_application_proposal_offered` vast (aangeboden per rij, en hoeveel er wegvielen) en `annotation_application_proposal_answered` (overgenomen en afgewezen per rij). Het gaat alleen om tellingen, nooit om brontekst.

**Kwaliteit:** de proef op echte opgeslagen annotaties (precisie en recall per rij) is een apart issue, en moet gebeuren voordat de functie in productie wordt gebruikt. Hier is getest met een nep-provider.

## Besluiten (GO projectlead, 2026-12-03)

- **F1 en F2:** uitvoeren zoals beschreven in #1254 en #1255.
- **B1:** "Nieuwe annotatie" weghalen.
  - Na het opslaan geeft "Opslaan en naar volgend kennisobject" al een lege kaart.
  - Een opgeslagen kaart sluit met het exit-icoon terug naar de plek waar hij geopend is.
  - Er verdwijnt geen data of functie.
- **B2:** bij een gebouwd kennisobject is er geen prullenbak (verbergen, niet uitgeschakeld tonen).
- **B4:** verwijderen vraagt eerst om bevestiging. Er komt geen "Ongedaan maken": herstel van een teruggenomen kaart is niet onderzocht.
- **B3:** voorstellen accepteer je in één keer of per rij.
- **B5:** accepteren en weigeren worden per rij geteld via telemetrie.
- **Kwaliteitsproef:** F5 eerst bouwen; de proef op echte annotaties is een apart issue.

## Bewijs

- **`tests/browser_card_application_check.cjs` (Chromium, echte HTTP en PostgreSQL, nep-provider)** controleert:
  - zonder uitspraak is er geen knop;
  - er verschijnen 3 voorstellen; een verzonnen citaat en de uitspraak zelf ontbreken;
  - tonen schrijft niets;
  - één voorstel wordt per rij afgewezen en één overgenomen, de rest met "Alles accepteren";
  - alleen de overgenomen rijen staan in de opslag;
  - de B5-telling klopt per rij;
  - "Weigeren" schrijft niets;
  - het handmatige menu blijft werken;
  - op 1440 en 390 px is er geen horizontale scroll.
- **`tests/test_application_proposal_v1.py`** test het venster per sectie, de citaatregels en de tellingen zonder tekst.
- **De golden-route-tabel** is bijgewerkt met de twee nieuwe routes en niets anders.

- **`tests/browser_card_old_format_check.cjs` (Chromium, echte HTTP en PostgreSQL)** controleert:
  - een opgeslagen kaart wordt in de testdatabase een pre-042-versie; zo zou een oude back-up haar bevatten, via `tests/browser_old_format_annotation_fixture.py`;
  - de kaart toont de melding over het oude formaat, zonder aparte knop;
  - de gewone opslagknop staat aan;
  - één klik geeft precies één nieuwe versie in het huidige formaat, met dezelfde selectie, status `ready` en zonder historische bevinding.
  - Zonder de omzetlogica "slaagt" de opslag zonder save, en faalt de test.

- **`tests/browser_card_discard_check.cjs` (Chromium, echte HTTP en PostgreSQL)** controleert:
  - een lege kaart heeft geen prullenbak;
  - na bevestigen gaat er precies één save met `withdrawn` uit, voor precies die kaart, en dat blijft zo na herladen; de andere kaart blijft;
  - annuleren met de knop of met Escape schrijft niets;
  - een opgeslagen losse selectie wordt ook teruggenomen;
  - op 375, 768, 1024 en 1440 px is er geen horizontale scroll en zijn de knoppen minstens 44 px hoog.
- **`tests/browser_human_build_check.cjs`:** de kaart van een gebouwd kennisobject toont geen prullenbak.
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
