"""Shared operations-console presentation and route-independent Review rendering helpers."""
from __future__ import annotations

import hashlib
import html
import re
from typing import Any
from urllib.parse import quote, urlencode
from fastapi import HTTPException
from src.review.beslisboom_path_v1 import CLOSED_BOOM_TYPES
from src.object_taxonomy_v1 import CLOSED_OBJECT_TYPES
from src.review.review_duty_v1 import review_duty_lane
from src.review.review_task_copy_v1 import APPLICABILITY_QUESTION
from src.review.review_task_v1 import REVIEW_TASKS
from src.review.source_context_review_v1 import role_of
from src.review.review_cockpit_v1 import SUITABILITY_VALUES
from src.ingest.ingest_limits_v1 import INGEST_PAYLOAD_TOO_LARGE, URL_DESTINATION_NOT_ALLOWED
from src.operations_console_v1 import (
    ConsoleError,
    OperationsConsole,
    REPO_ROOT,
    SNAPSHOT_OBJECT_WRITE_CONFLICT,
)
from src.review.review_disposition_v1 import definitive_review_disposition


COOKIE = "console_session"


BRAND_DIR = REPO_ROOT / "assets" / "brand"


def requested_review_task(value: str) -> str:
    task = value.strip()
    if task and task not in REVIEW_TASKS:
        raise HTTPException(status_code=404, detail="Not Found")
    return task


STATUS_LABELS = {
    "captured_not_published": "ingevoerd, niet gepubliceerd",
    "needs_review": "wacht op beoordeling",
    "approved": "goedgekeurd",
    "rejected": "afgewezen",
    "published": "gepubliceerd",
}


OBJECT_TYPE_LABELS = {
    "unclassified": "Nog niet geclassificeerd",
    "factual_finding": "Feitelijke constatering",
    "heading": "Kop",
    "definition": "Definitie",
    "explanation": "Toelichting",
    "condition": "Voorwaarde",
    "exception": "Uitzondering",
    "recommendation": "Aanbeveling",
    "path": "Pad — route of resultaatbundel",
    "node": "Knoop — vraag of beslispunt",
    "outcome": "Uitkomst — afsluitend advies",
}


PAGE_FINDING_COPY = {
    "docling_page_text_unverified": ("Docling vond op deze pagina geen tekst, maar de PDF zelf toont wel inhoud.",
                                     "Controleer de pagina. Zonder kennisinhoud: verantwoord haar. Met kennisinhoud: lever een betere bron aan."),
    "docling_page_text_only_furniture": ("Alle tekst op deze pagina is als kop- of voettekst herkend en daarom niet als bron gebruikt.",
                                         "Controleer de pagina. Zonder kennisinhoud (bijvoorbeeld colofon of copyright): verantwoord haar. Met kennisinhoud: meld het bij de beheerder."),
    "docling_page_non_text_content": ("Op deze pagina staat een afbeelding of scan zonder leesbare tekst; tekstherkenning (OCR) staat uit.",
                                      "Bevat de afbeelding kennis, lever dan een bron met tekst aan. Zo niet: verantwoord de pagina."),
    "docling_multipage_table_mapping_unresolved": ("Een tabel loopt over meerdere pagina’s; Metis kan de cellen niet aan één pagina koppelen.",
                                                   "Nog niet ondersteund. Verantwoord de pagina alleen als de tabel geen kennis bevat."),
    "docling_charspan_invalid": ("De tekstposities die Docling voor deze pagina gaf, kloppen niet met de tekst.",
                                 "Meld dit bij de beheerder; de adapter moet worden aangepast."),
    "docling_text_coverage_incomplete": ("Een deel van de tekst op deze pagina heeft geen bronpositie.",
                                         "Meld dit bij de beheerder; de adapter moet worden aangepast."),
    "docling_geometry_invalid": ("De paginaplaats van een tekstblok is ongeldig.",
                                 "Meld dit bij de beheerder; de adapter moet worden aangepast."),
    "docling_heading_level_invalid": ("Een kop op deze pagina heeft een ongeldig niveau.",
                                      "Meld dit bij de beheerder; de adapter moet worden aangepast."),
    "docling_item_spans_set_aside_page": ("Een tekstblok loopt door op een andere pagina die niet gebruikt kan worden.",
                                          "Los eerst de andere genoemde pagina op."),
}


BLOCKER_LABELS = {
    "second_named_reviewer_required": "Nog een andere benoemde reviewer moet goedkeuren.",
    "blocked_pending_immutable_locator": "Duurzame opslag ontbreekt; publicatie blijft geblokkeerd.",
    "object_tuple_required": "Nog niet alle vereiste passagebeoordelingen zijn afgerond. Ga naar Review en rond de open beoordelingen af.",
    "pre_review_processing_incomplete": "De verwerking is nog niet afgerond. Open de documentkaart in Vorming om de status en de volgende stap te bekijken.",
    "four_eyes_required": "De gekozen reviewinstellingen vereisen een tweede goedkeuring op dezelfde passageversie.",
    "review_four_eyes_choice_required": "Kies bij twee personen of het vierogenprincipe verplicht is.",
    "review_configuration_four_eyes_needs_two_reviewers": "Het vierogenprincipe kan alleen bij twee aangewezen personen.",
    "decision_tree_needs_all_reviewers_required": "Een beslisboom met twee personen vraagt nu nog het vierogenprincipe. Kies Ja of één beoordelaar.",
    "review_configuration_source_text_unavailable": "De opgeslagen brontekst is niet te laden; daardoor is niet te controleren of alle passages volgens de reviewkeuze zijn beoordeeld. Publiceren is geblokkeerd. Meld dit bij de beheerder.",
    "already_published": "Dit document is al gepubliceerd.",
    "g2_source_store_unavailable": "De bronopslag is niet bereikbaar. Publiceren is daarom geblokkeerd. Probeer later opnieuw; meld het bij de beheerder als dit blijft gebeuren.",
    "g2_source_checksum_mismatch": "Het opgeslagen bronbestand wijkt af van de gecontroleerde versie. Publiceren is geblokkeerd. Laat de beheerder dit onderzoeken.",
    "g2_source_verification_failed": "Metis kan het opgeslagen bronbestand niet betrouwbaar controleren. Publiceren is geblokkeerd. Meld dit bij de beheerder.",
    "prepublication_schema_invalid": "Een goedgekeurde passage mist gegevens die nodig zijn voor publicatie. Laat de beheerder controleren welke passage moet worden hersteld.",
    "prepublication_projection_failed": "Metis kon de publicatie niet voorbereiden. Controleer de publicatiestatus en meld dit bij de beheerder voordat je opnieuw probeert.",
}


ERROR_COPY = {
    "workflow_review_unavailable": "Metis kan de eerdere beoordelingen niet ophalen. Open de werkvoorraad opnieuw voordat je verdergaat.",
    "annotation_correction_pending": "Wacht op herbouw in Vorming. Daarna kun je de actuele versie beoordelen.",
    "docling_no_source_text": "Er is geen bruikbare brontekst vastgelegd. De verwerking is geblokkeerd. Controleer het bronbestand; lege en gescande pagina’s worden in deze route nog niet automatisch onderscheiden.",
    "docling_pages_unresolved": "Op één of meer pagina’s kon Metis niet vaststellen dat alle inhoud is ingelezen. Er zijn nog geen kennisobjecten gevormd. Per pagina staat hieronder wat er mis is en wat de herstelactie is; daarna kun je opnieuw verwerken.",
    "source_page_accounting_category_invalid": "Kies waarom deze pagina geen kennisinhoud bevat.",
    "source_page_accounting_note_required": "Licht in 10 tot 500 tekens toe waarom deze pagina geen kennisinhoud bevat.",
    "source_page_accounting_requires_unformed_source": "Een pagina verantwoorden kan alleen zolang er nog geen kennisobjecten zijn gevormd.",
    "source_page_accounting_not_required": "Deze pagina staat niet bij de onopgeloste pagina’s van de laatste verwerkingspoging.",
    "source_page_accounting_already_recorded": "Deze pagina is voor deze bevindingen al verantwoord. Start de verwerking opnieuw.",
    "docling_page_text_unverified": "Voor één of meer pagina’s is geen bruikbare brontekst vastgelegd. De verwerking is geblokkeerd. Controleer het bronbestand; lege en gescande pagina’s worden in deze route nog niet automatisch onderscheiden.",
    "processing_diagnostic_write_failed": "Het foutbewijs kon niet duurzaam worden opgeslagen. Laat de beheerder de opslag controleren voordat je opnieuw probeert.",
    "processing_recovery_reason_required": "Geef een reden op voor deze eenmalige herstelpoging.",
    "processing_recovery_not_required": "Eenmalig herstel is alleen beschikbaar voor een geblokkeerd document na het maximumaantal pogingen.",
    "processing_recovery_already_authorized": "Voor dit document is al een eenmalige herstelpoging toegestaan of gebruikt.",
    "pre_review_llm_proposal_rejected": "De voorcontrole heeft het modelvoorstel afgewezen omdat het niet aan de brongebonden controles voldoet. Er zijn geen nieuwe passages voor Review vrijgegeven. Meld de technische informatie hieronder bij de beheerder.",
    "pre_review_llm_provider_unavailable": "De modeldienst kon de voorcontrole niet afronden. Meld de technische informatie bij de beheerder om de verbindingsfout te onderzoeken.",
    "pre_review_llm_api_key_required": "De modeldienst is niet geconfigureerd. Laat de beheerder de configuratie van de voorcontrole controleren.",
    "pre_review_llm_model_required": "Het model voor de voorcontrole is niet ingesteld. Laat de beheerder de configuratie controleren.",
    "pre_review_llm_response_invalid": "De modeldienst gaf geen bruikbaar antwoord voor de voorcontrole. Meld dit bij de beheerder.",
    "pre_review_llm_response_empty": "De modeldienst gaf geen voorstel terug. De voorcontrole kon daardoor niet worden afgerond.",
    "pre_review_llm_refused": "De modeldienst heeft het verzoek geweigerd. Meld dit bij de beheerder.",
    "pre_review_llm_abstained": "De modeldienst kon geen veilig voorstel op basis van de bron maken. Meld dit bij de beheerder.",
    "account_fields_required": "Vul alle verplichte accountgegevens in en probeer opnieuw.",
    "cannot_silently_mutate": "Deze wijziging vereist een nieuwe versie met vastgelegde reden. Gebruik de correctieactie bij de passage.",
    "class_unchanged": "Het gekozen documenttype is al ingesteld. Kies een ander type als je het wilt wijzigen.",
    "correction_role_required": "Je account heeft geen rechten om een correctie uit te voeren. Vraag de beheerder om de juiste rol.",
    "curator_role_required": "Je account heeft geen rechten voor deze beheeractie. Vraag de beheerder om hulp.",
    "document_not_unique": "Meerdere documenten passen bij deze keuze. Open het bedoelde document via Documenten en voer de actie daar uit.",
    "immutable_source_recovery_failed": "Metis kan het oorspronkelijke bronbestand niet herstellen. Meld dit bij de beheerder voordat je verdergaat.",
    "immutable_source_storage_failed": "Het bronbestand kon niet veilig worden opgeslagen. Controleer of het document bij Documenten staat en meld dit bij de beheerder voordat je opnieuw inlevert.",
    "ingest_fields_required": "Vul de verplichte documentgegevens in: titel, versie, datum en onderwerp.",
    "invalid_class": "Dit documenttype wordt niet herkend. Kies een type uit de keuzelijst Klasse.",
    "invalid_ingest_kind": "Kies bij inleveren Nieuw document of Nieuwe versie van een bestaand document.",
    "multiple_parents_not_allowed": "Een passage kan maar één bovenliggende kop hebben. Kies de kop waaronder deze passage hoort.",
    "named_reviewer_must_have_reviewer_role": "Een gekozen beoordelaar heeft geen beoordelaarsrechten. Kies een andere beoordelaar of vraag de beheerder de rol te controleren.",
    "pre_review_reprocess_not_required": "Dit document komt niet in aanmerking voor deze herstelactie. Controleer de huidige status bij Documenten.",
    "pre_review_retry_requires_postgres": "Veilige herverwerking vereist de duurzame workflowopslag. Laat de beheerder de configuratie controleren.",
    "pre_review_retry_existing_work": "Dit document bevat al passages of beoordelingen. Deze herstelactie vervangt die niet.",
    "processing_attempt_in_progress": "Er loopt al een verwerkingspoging voor dit document. Bekijk de technische diagnose voor de voortgang.",
    "processing_attempt_expired": "De vorige verwerkingspoging is onderbroken of verlopen. Open de documentkaart in Vorming voor de beschikbare vervolgstap.",
    "processing_attempt_not_active": "Deze verwerkingspoging is niet meer actief. Het resultaat is niet toegepast.",
    "processing_command_id_invalid": "De verwerkingsopdracht is ongeldig. Open het document opnieuw in Vorming en probeer het nogmaals.",
    "processing_command_conflict": "Deze opdracht hoort bij een andere verwerkingspoging. Open het document opnieuw in Vorming.",
    "processing_dependency_failed": "De verwerking kon niet worden afgerond door een technische fout. Het bestaande werk is behouden.",
    "pre_review_llm_connection_timeout": "De verbinding met de modeldienst kwam niet binnen de ingestelde tijd tot stand. Het document is bewaard.",
    "pre_review_llm_connection_failed": "De verbinding met de modeldienst is mislukt. Het document is bewaard.",
    "pre_review_llm_inactivity_timeout": "De modeldienst gaf binnen de ingestelde wachttijd geen transportantwoord meer. Dit zegt niets over de juistheid van het document.",
    "pre_review_llm_processing_timeout": "De maximale duur van de modelaanroep is bereikt. Het document en bestaand reviewwerk zijn bewaard.",
    "pre_review_llm_processing_in_progress": "Er loopt een verwerkingspoging. De kernel bewaakt de eindtijd; transportactiviteit is geen inhoudelijke voortgang.",
    "pre_review_llm_limits_invalid": "De ingestelde verwerkingsgrenzen zijn ongeldig. Laat de beheerder de configuratie controleren.",
    "pre_review_llm_transport_unsupported": "Deze verwerkingsroute vereist de ondersteunde Linux-runtime.",
    "processing_retry_cooldown": "Een nieuwe poging is nog niet mogelijk vóór de vermelde herprobeertijd. Externe annulering van het eerdere verzoek is onbekend.",
    "processing_attempt_limit_reached": "Het ingestelde maximumaantal pogingen is bereikt. Laat de beheerder de oorzaak onderzoeken.",
    "processing_structural_limit": "Deze opdracht overschrijdt een invoer- of uitvoergrens. Herhalen zonder de oorzaak te wijzigen is geen herstel.",
    "processing_prose_transition_required": "Deze AI-verwerking is expliciet gestopt. Bronwerk en bewijs zijn bewaard. Open de richtlijn in Vorming om de bron te annoteren.",
    "processing_timeout": "De verwerking is niet op tijd afgerond. Het bestaande werk is behouden; start zo nodig een nieuwe poging.",
    "pre_review_no_reviewable_candidates": "De voorcontrole heeft geen passages vrijgegeven die de toelatingscontroles doorstaan. Bekijk de technische diagnose.",
    "source_formation_incomplete": "Geldige voorstellen zijn bewaard. Er staat nog onopgelost vormingswerk open; publicatie is geblokkeerd.",
    "public_signup_forbidden": "Je kunt zelf geen account aanmaken. Vraag de beheerder om toegang tot Metis.",
    "replaces_snapshot_id_required": "Kies welk bestaand document deze nieuwe versie vervangt.",
    "review_failed": "De beoordeling kon niet worden afgerond. Controleer de huidige passagestatus en meld dit bij de beheerder als de oorzaak niet zichtbaar is.",
    "reviewer_not_named_on_snapshot": "Je bent niet aangewezen als beoordelaar voor dit document. Vraag de verantwoordelijke voor het document om je toe te wijzen.",
    "primary_replacement_required": "Je kunt de primaire reviewer niet archiveren. Kies ‘Reviewer vervangen’ en wijs in dezelfde handeling een vervanger aan.",
    "reviewer_already_assigned": "Deze reviewer neemt al deel aan dit traject. Kies een andere reviewer.",
    "independent_replacement_required": "Kies een andere, beschikbare reviewer die nog geen actieve of verplichte plek in dit traject heeft.",
    "required_participation_cannot_be_downgraded": "Deze reviewer heeft nog een verplichte plek. Heractiveer die als verplicht of wijs een vervanger aan.",
    "active_participation_required": "Deze deelname is niet meer actief. Open het deelnemersbeheer opnieuw om de actuele mogelijkheden te zien.",
    "participation_not_found": "Deze deelname is niet gevonden. Open het deelnemersbeheer opnieuw.",
    "reviewer_unavailable": "Dit account is niet beschikbaar als reviewer. Kies een actieve menselijke reviewer.",
    "participation_publisher_required": "Voor deze wijziging is een publisher nodig. Een toegewezen reviewer mag alleen een andere optionele reviewer toevoegen.",
    "legacy_participation_activation_requires_publisher": "Een publisher moet het deelnemersbeheer voor dit bestaande traject eerst activeren.",
    "snapshot_object_write_conflict": "Dit traject is intussen gewijzigd. Open de pagina opnieuw en controleer de actuele situatie voordat je de handeling herhaalt.",
    "revision_schema_invalid": "De correctie levert een ongeldige passage op. Controleer je wijziging en meld dit bij de beheerder als opslaan blijft mislukken.",
    "source_continuation_changed": "De bronaanvulling is tussentijds gewijzigd. Open de passage opnieuw en controleer de actuele aanvulling.",
    "source_continuation_not_available": "Er is geen bronaanvulling beschikbaar voor deze passage. Open de passage opnieuw om de actuele mogelijkheden te zien.",
    "source_continuation_not_literal": "De aanvulling komt niet letterlijk overeen met de bron. Controleer de oorspronkelijke tekst voordat je verdergaat.",
    "unknown_account": "Dit account is niet gevonden. Open de accountlijst opnieuw en controleer je keuze.",
    "unknown_document": "Dit document is niet gevonden. Kies het opnieuw via Documenten.",
    "unknown_rereview_scope": "De gekozen omvang van de herbeoordeling wordt niet herkend. Kies een optie uit de keuzelijst.",
    "unsupported_official_file": "Dit bestandstype wordt niet ondersteund. Lever een PDF, HTML-bestand of ondersteunde beslisboomexport in.",
    "username_already_exists": "Deze gebruikersnaam bestaat al. Kies een andere naam of gebruik het bestaande account.",

    "invalid_store_path": "De bestandsnaam kan niet veilig worden verwerkt. Hernoem het bestand, bijvoorbeeld naar eenzaamheid.pdf, en kies het opnieuw.",
    "not_authenticated": "Je sessie is verlopen of je bent nog niet aangemeld. Meld je aan om verder te gaan.",
    "invalid_credentials": "De gebruikersnaam en het wachtwoord komen niet overeen. Controleer beide en probeer opnieuw.",
    "uploader_cannot_be_sole_required_reviewer": "Bij de expliciete policy kan een bevoegde uploader zelf afronden. Iedere verplicht gekozen reviewer moet onafhankelijk deelnemen. PDF-beslisbomen gebruiken de expliciete policy.",
    "word_not_first_wave": "Dit Word-bestand kan niet worden verwerkt. Sla het op als PDF en lever die PDF in.",
    "story_html_boom_player_out_of_first_wave": "Deze interactieve beslisboom kan niet als HTML-pagina worden ingeleverd. Vraag de beheerder om een ondersteunde export.",
    "story_html_alone_insufficient": "Dit HTML-bestand bevat niet de volledige beslisboom. Vraag de beheerder om een volledige beslisboomexport.",
    "live_rest_not_sole_source": "Deze koppeling levert geen vaste bronversie op. Vraag de beheerder om een volledige beslisboomexport.",
    "live_rest_sole_source": "Deze koppeling levert geen vaste bronversie op. Vraag de beheerder om een volledige beslisboomexport.",
    "outcome_review_failed": "De beslisboomuitkomst is nog niet compleet. Controleer de tekst, afzonderlijke adviezen en de koppeling met de bijbehorende voorwaarde.",
    "outcome_relation_unconfirmed": "Koppel deze uitkomst eerst aan de bijbehorende voorwaarde met de relatie ‘geldt indien’.",
    "outcome_strength_required": "Kies DOEN, OVERWEEG of NIET DOEN voor een handelingsuitkomst.",
    "empty_boom_freeze": "De beslisboomexport bevat geen stappen en uitkomsten. Controleer de export of vraag een nieuwe aan.",
    "structured_repair_required": "Voor deze correctie is een nieuwe versie van het kennisobject nodig.",
    "invalid_boom_freeze": "Metis herkent dit bestand niet als beslisboomexport. Controleer of je het juiste bestand hebt gekozen.",
    "condition_fused_into_outcome": "Leg de voorwaarde ook vast met de relatie ‘geldt indien’, zodat duidelijk is wanneer deze uitkomst geldt.",
    "official_file_or_url_required": "Kies een HTML-, PDF- of boom-freezebestand, of een URL.",
    "named_reviewers_required": "Kies minstens één andere reviewer dan jezelf.",
    "review_configuration_required": "Kies een reviewkeuze: alleen jij, één andere reviewer of twee andere reviewers.",
    "review_configuration_policy_conflict": "De reviewkeuze en de reviewdeelname noemen verschillende reviewers. Maak beide gelijk.",
    "unknown_reader": "Een gekozen lezer is niet gevonden. Kies lezers uit de keuzelijst.",
    "publisher_role_required": "Je account heeft geen rechten om te publiceren. Vraag een bevoegde publiceerder om deze stap uit te voeren.",
    "reviewer_role_required": "Je account heeft geen rechten om te beoordelen. Vraag de beheerder om de juiste rol.",
    "researcher_role_required": "Je account heeft geen rechten om documenten in te leveren. Vraag de beheerder om de juiste rol.",
    "live_url_html_not_allowed": "Een live HTML-URL kan niet worden ingeleverd. Lever een HTML-bestand of een PDF-URL in.",
    "unknown_object_type": "Het gekozen passagetype is niet beschikbaar. Kies een type uit de keuzelijst.",
    "blocked_candidate_not_reviewable": "Deze passage voldoet nog niet aan de voorwaarden voor beoordeling. Bekijk de reden bij de passage en controleer de bron.",
    "object_type_not_confirmed": "Bevestig eerst het passagetype met een keuze uit de keuzelijst.",
    "unknown_role": "Alleen researcher, reviewer of publisher zijn toegestaan.",
    "forbidden_reviewer_identity": "Deze identiteit kan niet als beoordelaar worden gebruikt. Kies een persoonlijk account van de beoordelaar.",
    "unknown_relation_type": "Deze relatie is niet beschikbaar. Kies een relatie uit de keuzelijst.",
    "knowledge_relation_review_required": "Controleer en bevestig eerst de voorgestelde relaties.",
    "knowledge_relation_target_stale": "Een gekoppeld kennisobject is gewijzigd. Controleer de relaties opnieuw.",
    "knowledge_relation_target_missing": "Een gekoppelde passage bestaat niet meer in deze werkversie. Open de beoordeling opnieuw en controleer de koppelingen.",
    "knowledge_relation_choice_not_available": "De gekozen koppeling is niet meer beschikbaar. Open de beoordeling opnieuw en controleer de huidige koppelingen.",
    "knowledge_relation_source_version_stale": "Het bronobject is gewijzigd. Open de review opnieuw.",
    "knowledge_relation_endpoint_type_invalid": "De koppeling past niet bij de typen van de twee passages. Controleer de passagetypen en kies daarna een passende relatie.",
    "second_review_not_required": "Voor deze passage is geen tweede beoordeling nodig. Bekijk je open beoordelingen op het Review-werkbord.",
    "second_review_not_available": "Deze tweede beoordeling is niet meer actueel. Open het Review-werkbord voor je huidige taken.",
    "first_review_required": "De eerste beoordeling is nog niet afgerond. Laat die afronden voordat je de tweede beoordeling uitvoert.",
    "independent_second_reviewer_required": "De tweede beoordeling moet door iemand anders dan de eerste beoordelaar worden uitgevoerd. Vraag een andere beoordelaar deze taak op te pakken.",
    "second_review_command_required": "Open deze passage via de taak voor tweede beoordeling op het Review-werkbord.",
    "open_original_required": "Open eerst de bronpassage. Type bevestigen zonder het origineel is niet toegestaan.",
    "source_locator_missing": "De verwijzing naar de oorspronkelijke passage ontbreekt. Laat de beoordeling open en vraag de beheerder om de bronverwijzing te controleren.",
    "freeze_bytes_missing": "Het oorspronkelijke bronbestand is niet beschikbaar. Laat de beoordeling open en meld dit bij de beheerder.",
    "locator_kind_mismatch": "De bronverwijzing past niet bij het opgeslagen bestand. Meld dit bij de beheerder zodat de juiste passage kan worden geopend.",
    "unsupported_locator": "Metis kan deze bronverwijzing niet openen. Laat de beoordeling open en meld dit bij de beheerder.",
    "invalid_review_decision": "Kies een eindoordeel: goedkeuren, goedkeuren na correctie, afwijzen of later beoordelen.",
    "suitability_required": "Kies of de passage geschikt is.",
    "review_disposition_conflict": f"Je keuze bij ‘{APPLICABILITY_QUESTION}’ past niet bij je besluit. Je beoordeling is niet opgeslagen. Ga terug naar de passage en kies een besluit dat past.",
    "review_comment_required": "Geef een toelichting bij goedkeuren na correctie of afwijzen.",
    "source_date_required": "Vul de publicatiedatum uit het colofon in.",
    "invalid_source_date": "Gebruik een geldige kalenderdatum.",
    "source_version_required": "Vul het versienummer van het brondocument in, bijvoorbeeld 1.0.",
    "invalid_source_version": "Versie is alleen getallen met punten, bijvoorbeeld 1.0. Geen jaartal en geen v-voorvoegsel.",
    "fast_lane_heading_required": "Je kunt alleen koppen in één keer bevestigen. Beoordeel andere passages afzonderlijk.",
    "recommendation_strength_requires_recommendation": "Sterkte hoort alleen bij een aanbeveling.",
    "source_context_role_invalid": "Kies of de brontekst een label of aanvullende context is.",
    "source_context_reason_required": "Licht toe waarom deze bronrol en koppeling juist zijn.",
    "source_context_command_required": "Het formulier is niet volledig. Open de passage opnieuw en vul de koppeling in.",
    "source_context_command_conflict": "Deze opdracht is al opgeslagen met andere keuzes. Open de passage opnieuw voor een nieuwe opdracht.",
    "source_context_target_required": "Selecteer minstens één passage die deze context nodig heeft. Gebruik de aparte actie om alle koppelingen te verwijderen.",
    "source_context_target_invalid": "Kies een inhoudelijke passage uit dit document. Een kop, het label zelf of een ander contextfragment kan hier geen doel zijn.",
    "source_context_evidence_required": "Het exacte bronbewijs ontbreekt. Laat de koppeling open en vraag de beheerder de bronverwijzing te controleren.",
    "source_group_members_changed": "De groep is gewijzigd sinds je hem opende. Er is niets uitgesloten of teruggedraaid; laad de pagina opnieuw.",
    "source_group_command_invalid": "Deze groepsbevestiging is onvolledig of te groot (maximaal 50 bronregels). Er is niets gewijzigd.",
    "source_group_unknown": "Dit groepsbesluit bestaat niet voor dit document. Er is niets gewijzigd.",
    "source_exclusion_not_proposed": "Deze selectie bevat inhoudelijk of gewijzigd bronwerk. Controleer de bronafhandeling opnieuw; er is niets uitgesloten.",
    "source_context_not_knowledge": "Dit is bronbewijs, geen gevormd kennisobject. Verantwoord het brongebruik of herstel de kennisvorming; keur deze bronregel niet als kennisobject goed.",
    "source_context_review_incomplete": "Een broncontextkoppeling verwijst naar gewijzigde of ontbrekende tekst. Controleer de koppeling en beoordeel de betrokken passages opnieuw.",
    "source_context_check_required": "Controleer de bron en bevestig dit voordat je de koppeling opslaat.",
    "source_context_independent_transaction_required": "De broncontext kon niet als zelfstandige opdracht worden opgeslagen. Er is niets bevestigd; laat de beheerder de workflowopslag controleren.",
    "invalid_parent_structure": "Deze kop kan niet boven deze passage worden geplaatst. Kies een kop die hoger in de documentstructuur staat.",
    "unknown_recommendation_strength": "Kies DOEN, OVERWEEG of NIET DOEN.",
    "recommendation_direction_required": "Kies of de aanbeveling iets aanraadt of afraadt.",
    "recommendation_strength_confirmation_required": "Kies sterk, zwak of niet vermeld in de bron.",
    "recommendation_direction_source_conflict": "De gekozen richting spreekt het expliciete bronlabel tegen.",
    "recommendation_direction_evidence_missing": "Metis vindt geen bronbewijs voor de gekozen richting. Controleer de oorspronkelijke passage. Laat de beoordeling open als de bron onvoldoende duidelijk is.",
    "recommendation_strength_label_binding_mismatch": "Het sterktelabel past niet bij deze versie. Controleer de bron in Vorming.",
    "recommendation_strength_evidence_required": "Metis herkent in de bron geen expliciete aanduiding die je keuze Sterk of Zwak ondersteunt. Controleer de oorspronkelijke passage en de context. Vermeldt de bron geen sterkte? Kies Niet vermeld in de bron. Staat de sterkte er wel expliciet? Laat de beoordeling open en meld dit bij de beheerder.",
    "recommendation_strength_not_stated_conflict": "De bron bevat wel een expliciete sterkteaanduiding; kies sterk of zwak, of laat de beoordeling open als de herkende bronverwijzing niet klopt.",
    "recommendation_semantics_confirmation_invalid": "De richting en sterkte konden niet samen worden bevestigd. Controleer beide keuzes aan de hand van de oorspronkelijke passage.",
    "legacy_recommendation_strength_not_allowed": "DOEN, OVERWEEG en NIET DOEN zijn voor nieuwe richtlijnaanbevelingen vervangen door aparte richting en sterkte.",
    "published_objects_must_not_be_rewritten": "Deze passage is al gepubliceerd. Lever een nieuwe documentversie in om een wijziging te laten beoordelen.",
    "unknown_object": "Deze passage is niet meer beschikbaar. Open het document opnieuw via Review.",
    "entra_access_denied": "Je account heeft geen toegang tot Metis. Vraag de beheerder om toegang.",
    "entra_local_auth_disabled": "Aanmelden met een lokaal wachtwoord is uitgeschakeld. Gebruik de organisatieaanmelding.",
    "unknown_snapshot": "Dit document is niet meer beschikbaar. Ga naar Documenten en kies het document opnieuw.",
    "delete_confirmation_required": "Bevestig eerst dat je dit nog niet gepubliceerde document wilt verwijderen.",
    "delete_title_confirmation_required": "Typ de exacte documenttitel om te bevestigen.",
    "published_projection_must_not_be_deleted": "Dit document is gepubliceerd en kan hier niet worden verwijderd. Vraag de beheerder naar de procedure voor intrekken.",
    "publish_confirmation_required": "Bevestig eerst dat je de gereviewde kennisobjecten wilt publiceren.",
    "object_publication_required": "Open Publiceren en kies de kennisobjecten die je wilt vrijgeven.",
    "document_release_selection_changed": "De beslisboom of de beoordeling is gewijzigd. Open Publiceren opnieuw.",
    "already_published": "Dit document is al gepubliceerd. Controleer de publicatiestatus; opnieuw publiceren is niet nodig.",
    "g2_source_store_unavailable": "De bronopslag is niet bereikbaar. Publiceren is daarom geblokkeerd. Probeer later opnieuw; meld het bij de beheerder als dit blijft gebeuren.",
    "g2_source_checksum_mismatch": "Het opgeslagen bronbestand wijkt af van de gecontroleerde versie. Publiceren is geblokkeerd. Laat de beheerder dit onderzoeken.",
    "g2_source_verification_failed": "Metis kan het opgeslagen bronbestand niet betrouwbaar controleren. Publiceren is geblokkeerd. Meld dit bij de beheerder.",
    "prepublication_schema_invalid": "Een goedgekeurde passage mist gegevens die nodig zijn voor publicatie. Laat de beheerder controleren welke passage moet worden hersteld.",
    "prepublication_projection_failed": "Metis kon de publicatie niet voorbereiden. Controleer de publicatiestatus en meld dit bij de beheerder voordat je opnieuw probeert.",
    "object_tuple_required": "Nog niet alle vereiste passagebeoordelingen zijn afgerond. Ga naar Review en rond de open beoordelingen af.",
    "unpublished_delete_role_required": "Je account heeft geen rechten om dit document te verwijderen. Vraag een onderzoeker of beoordelaar om deze stap uit te voeren.",
    "unpublished_delete_not_permitted": "Alleen de uploader van dit document of een publicatiebeheerder verwijdert een ongepubliceerd document.",
    "hide_selected_objects_forbidden": "Losse passages kunnen niet worden verborgen terwijl dit document in beoordeling blijft. Rond de beoordeling van deze passages af.",
    "knowledge_class_change_requires_successor": "Omzetten tussen een beslisboom en een ander documenttype maakt nieuwe kennisobjecten. Maak daarvoor via Review → Nieuwe werkrevisie een opvolgende werkrevisie met het nieuwe documenttype; dit document blijft ongewijzigd.",
    "decision_graph_class_change_requires_successor": "Omzetten tussen een beslisboom en een ander documenttype maakt nieuwe kennisobjecten. Maak daarvoor via Review → Nieuwe werkrevisie een opvolgende werkrevisie met het nieuwe documenttype; dit document blijft ongewijzigd.",
    "class_change_confirmation_required": "Bevestig eerst de consequentie van Klasse wijzigen.",
    "source_discrepancy_requires_correction_or_rejection": "Je hebt een afwijking van de oorspronkelijke bron gemeld. Daardoor kun je deze versie niet goedkeuren of uitstellen.",
    "source_discrepancy_invalid": "Kies een discrepantie uit de lijst.",
    "source_discrepancy_not_applicable": "Een discrepantie meld je bij een kennisobject, niet bij een kop of brontekst zonder kennisobject.",
    "published_class_change_blocked": "Van een gepubliceerd document kun je het documenttype niet wijzigen. Lever een nieuwe versie in.",
    "cross_model_reextract_required": "Dit document moet opnieuw worden verwerkt om het naar het gekozen documenttype om te zetten.",
    "source_identity_must_not_change": "Deze actie mag de oorspronkelijke brongegevens niet wijzigen. Lever een nieuw document of een nieuwe versie in.",
    INGEST_PAYLOAD_TOO_LARGE: "Het bestand of de download is te groot. Lever een kleiner HTML- of PDF-bestand in.",
    URL_DESTINATION_NOT_ALLOWED: "Deze URL wijst naar een interne bestemming en kan niet worden ingeleverd.",
    SNAPSHOT_OBJECT_WRITE_CONFLICT: (
        "Deze beoordeling is niet opgeslagen. Het document is tussentijds gewijzigd. "
        "Je invoer staat nog in het formulier; sla opnieuw op."
    ),
    "pre_review_llm_response_not_completed": "De semantische verwerking is niet afgerond. Het onvolledige antwoord is niet toegepast. Probeer de verwerking opnieuw; blijft dit gebeuren, laat de beheerder de verwerkingsgegevens controleren.",
    "unpublished_delete_requires_independent_transaction": "Het document is niet verwijderd. Rond de andere bewerking eerst af en probeer daarna opnieuw te verwijderen.",
}


RELATION_LABELS = {
    "applies_if": "geldt indien",
    "except_if": "geldt niet indien",
    "defines": "definieert",
    "explains": "licht toe",
    "supported_by": "onderbouwd door",
    "supersedes": "vervangt",
    "parent": "bovenliggend",
    "child": "onderliggend",
}


def _esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _status_label(state: str) -> str:
    return STATUS_LABELS.get(state, state.replace("_", " "))


def _object_type_label(value: str | None) -> str:
    return OBJECT_TYPE_LABELS.get(value or "", (value or "").replace("_", " "))


def _metis_mark() -> str:
    return (
        '<img class="metis-mark" src="/brand/metis-mark.jpg" '
        'width="96" height="72" alt="">'
    )


def _brand_stylesheet_url(name: str) -> str:
    stylesheet = BRAND_DIR / name
    url = "/brand/" + name
    if stylesheet.is_file():
        # ZIP entries have fixed mtimes; version by content, not Last-Modified.
        url += "?v=" + hashlib.sha256(stylesheet.read_bytes()).hexdigest()[:16]
    return url


_CONSOLE_NAV_END = "<!-- end of Metis console navigation -->"


def _page(body: str, *, title: str | None = None, light: bool = False,
          stylesheets: tuple[str, ...] = (), main_id: str | None = None) -> str:
    from src.console_release_v1 import console_release
    # Existing route renderers compose the shared navigation before their body.
    # Its explicit boundary keeps navigation and persistent controls out of main.
    navigation, boundary, content = body.partition(_CONSOLE_NAV_END)
    if not boundary:
        navigation, content = "", body
    if main_id is None:
        main_id = "hoofdinhoud"
        content = f'<main id="{main_id}" tabindex="-1">{content}</main>'
    release = console_release()
    page_title = title or "V&amp;VN Data Services — Interne operations console"
    stylesheet_url = _brand_stylesheet_url("console.css")
    additional_stylesheets = "".join(
        f'<link rel="stylesheet" href="{_esc(_brand_stylesheet_url(name))}">\n'
        for name in stylesheets
    )
    return f"""<!doctype html>
<html lang="nl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{page_title}</title>
<script>
try {{
  const saved = location.pathname === '/login' || {'true' if light else 'false'} ? 'light' : localStorage.getItem('metis-theme');
  document.documentElement.dataset.theme = ['light', 'dark', 'glass'].includes(saved)
    ? saved : (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
}} catch (_) {{ document.documentElement.dataset.theme = 'light'; }}
</script>
<link rel="stylesheet" href="{stylesheet_url}">
{additional_stylesheets}</head>
<body>
<div class="shell">
<div class="canvas">
<a class="console-skip-link" href="#{_esc(main_id)}">Naar hoofdinhoud</a>
{navigation}{content}
<footer class="console-release" aria-label="Metis-versie">
  <span data-product-version>{_esc(release['label'])}</span>
  <a class="quiet release-notes-link" href="/wat-is-nieuw">Wat is nieuw?</a>
</footer>
</div>
</div>
<script>
const sessionWarning = document.querySelector('[data-session-warning]');
const sessionWarningTitle = document.querySelector('#session-warning-title');
const sessionWarningText = document.querySelector('[data-session-warning-text]');
const sessionCountdown = document.querySelector('[data-session-countdown]');
const sessionRenew = document.querySelector('[data-session-renew]');
let sessionRemaining = null;
let sessionReason = '';
let sessionTimer = null;
const sessionPath = location.pathname + location.search;

const formatSessionRemaining = (seconds) => {{
  const value = Math.max(0, Number(seconds) || 0);
  const minutes = Math.floor(value / 60);
  const secs = String(Math.floor(value % 60)).padStart(2, '0');
  return `${{minutes}}:${{secs}}`;
}};

const renderSessionWarning = () => {{
  if (!sessionWarning || sessionRemaining === null) return;
  if (sessionRemaining > 120) {{
    sessionWarning.hidden = true;
    return;
  }}
  sessionWarning.hidden = false;
  sessionCountdown.textContent = formatSessionRemaining(sessionRemaining);
  let title = 'Je sessie verloopt bijna';
  let text = 'Je wordt wegens inactiviteit automatisch uitgelogd.';
  let action = 'Blijf ingelogd';
  if (sessionRemaining <= 0) {{
    title = 'Je sessie is verlopen';
    text = 'Je sessie is verlopen. Meld opnieuw aan om verder te gaan.';
    action = 'Opnieuw aanmelden';
  }} else if (sessionReason === 'absolute') {{
    text = 'Je maximale sessieduur is bijna bereikt. Meld opnieuw aan.';
    action = 'Opnieuw aanmelden';
  }}
  if (sessionWarningTitle.textContent !== title) sessionWarningTitle.textContent = title;
  if (sessionWarningText.textContent !== text) sessionWarningText.textContent = text;
  if (sessionRenew.textContent !== action) sessionRenew.textContent = action;
}};

const applySessionStatus = (status) => {{
  sessionRemaining = Number(status.remaining_seconds);
  sessionReason = String(status.warning_reason || '');
  renderSessionWarning();
}};

const pollSessionStatus = async () => {{
  if (location.pathname === '/login' || location.pathname.startsWith('/auth/')) return;
  try {{
    const response = await fetch('/session/status', {{
      credentials: 'same-origin',
      cache: 'no-store',
      headers: {{'Accept': 'application/json'}}
    }});
    if (response.status === 404) return;
    if (response.status === 401) {{
      sessionRemaining = 0;
      sessionReason = 'idle';
      renderSessionWarning();
      return;
    }}
    if (!response.ok) return;
    applySessionStatus(await response.json());
  }} catch (_) {{}}
}};

if (sessionRenew) sessionRenew.addEventListener('click', async () => {{
  if (sessionReason === 'absolute' || sessionRemaining === 0) {{
    location.href = '/auth/microsoft?next=' + encodeURIComponent(sessionPath);
    return;
  }}
  try {{
    const response = await fetch('/session/renew', {{
      method: 'POST',
      credentials: 'same-origin',
      cache: 'no-store',
      headers: {{'Accept': 'application/json'}}
    }});
    if (response.status === 401) {{
      location.href = '/auth/microsoft?next=' + encodeURIComponent(sessionPath);
      return;
    }}
    if (!response.ok) return;
    applySessionStatus(await response.json());
  }} catch (_) {{}}
}});
if (sessionWarning) {{
  pollSessionStatus();
  window.setInterval(pollSessionStatus, 30000);
  sessionTimer = window.setInterval(() => {{
    if (sessionRemaining === null || sessionRemaining <= 0) return;
    sessionRemaining -= 1;
    if (sessionRemaining <= 120) renderSessionWarning();
  }}, 1000);
}}

const consoleMenu = document.querySelector('[data-console-menu]');
if (consoleMenu) {{
  consoleMenu.hidden = false;
  consoleMenu.addEventListener('click', () => {{
    consoleMenu.setAttribute('aria-expanded', String(consoleMenu.getAttribute('aria-expanded') !== 'true'));
  }});
  consoleMenu.closest('header').addEventListener('keydown', (event) => {{
    if (event.key !== 'Escape' || event.defaultPrevented ||
        consoleMenu.getAttribute('aria-expanded') !== 'true' || !consoleMenu.getClientRects().length) return;
    event.preventDefault();
    consoleMenu.setAttribute('aria-expanded', 'false');
    consoleMenu.focus();
  }});
}}
document.querySelectorAll('[data-theme-picker]').forEach((picker) => {{
  picker.value = document.documentElement.dataset.theme;
  picker.hidden = false;
  picker.addEventListener('change', () => {{
    document.documentElement.dataset.theme = picker.value;
    try {{ localStorage.setItem('metis-theme', picker.value); }} catch (_) {{}}
  }});
}});
document.querySelectorAll('[data-select-review-batch]').forEach((button) => {{
  button.addEventListener('click', () => {{
    button.closest('form').querySelectorAll('[name="object_ids"]').forEach((input) => {{
      input.checked = true;
    }});
  }});
}});
document.querySelectorAll('[data-clear-review-batch]').forEach((button) => {{
  button.addEventListener('click', () => {{
    button.closest('form').querySelectorAll('[name="object_ids"]').forEach((input) => {{
      input.checked = false;
    }});
  }});
}});
document.querySelectorAll('[data-review-form]').forEach((form) => {{
  const decision = form.querySelector('[name="decision"]');
  const eindoordeel = form.querySelectorAll('[name="eindoordeel"]');
  const type = form.querySelector('[name="confirmed_object_type"]');
  const typeAction = form.querySelectorAll('[name="type_action"]');
  const proposed = form.querySelector('[name="proposed_object_type"]');
  const comment = form.querySelector('[name="comment"]');
  const commentField = form.querySelector('[data-comment-field]');
  const hint = form.querySelector('[data-decision-hint]');
  const submit = form.querySelector('[data-submit-review]');
  const stamp = form.querySelector('[data-stamp-block]');
  const strength = stamp ? stamp.querySelector('[name="recommendation_strength"]') : null;
  const semantics = form.querySelector('[data-recommendation-semantics-block]');
  const direction = form.querySelectorAll('[name="recommendation_direction"]');
  const strengthLevel = form.querySelectorAll('[name="recommendation_strength_level"]');
  const suitability = form.querySelectorAll('[name="suitability"]');
  const relationAck = form.querySelector('[name="relation_review_ack"]');
  const selected = (nodes) => {{
    const hit = Array.from(nodes || []).find((node) => node.checked);
    return hit ? hit.value : '';
  }};
  const fitting = Array.from(form.querySelectorAll('[data-allowed-for] [name="eindoordeel"]'));
  const lockedByServer = new Set(fitting.filter((node) => node.disabled));
  // data-allowed-for is written from the kernel's disposition rule.
  const fitDecisions = () => {{
    const chosen = selected(suitability);
    let cleared = false;
    fitting.forEach((node) => {{
      const fits = !chosen || node.closest('[data-allowed-for]').dataset.allowedFor.split(' ').includes(chosen);
      node.disabled = lockedByServer.has(node) || !fits;
      if (!fits && node.checked) {{
        node.checked = false;
        cleared = true;
      }}
    }});
    if (cleared && decision) decision.value = '';
    return cleared;
  }};
  // data-steps-for comes from the same rule: steps a suitability closes are hidden and not sent.
  const stepGroups = Array.from(form.querySelectorAll('[data-steps-for]'));
  const closedNote = form.querySelector('[data-steps-closed]');
  const stepFields = (group) => Array.from(group.querySelectorAll('input, select, textarea'));
  const lockedSteps = new Set(stepGroups.flatMap((group) => stepFields(group).filter((node) => node.disabled)));
  const fitSteps = (restore) => {{
    const chosen = selected(suitability);
    let approvalClosed = false;
    stepGroups.forEach((group) => {{
      const open = !chosen || group.dataset.stepsFor.split(' ').includes(chosen);
      group.hidden = !open;
      if (!open && group.dataset.steps === 'approval') approvalClosed = true;
      stepFields(group).forEach((node) => {{
        if (!open) node.disabled = true;
        else if (restore) node.disabled = lockedSteps.has(node);
      }});
    }});
    if (closedNote) closedNote.hidden = !approvalClosed;
  }};
  const liveType = () => {{
    const action = selected(typeAction);
    if (action === 'dit_klopt' && proposed && proposed.value) return proposed.value;
    return type ? type.value : '';
  }};
  const updateStamp = () => {{
    const card = form.closest('[data-confirmed-type]');
    const confirmedType = card ? (card.getAttribute('data-confirmed-type') || '') : '';
    const confirmingProposal = selected(typeAction) === 'dit_klopt';
    const live = liveType();
    const showLegacy = Boolean(stamp) && live === 'outcome' && (
      confirmedType === 'outcome' || confirmingProposal
    );
    const showSemantics = Boolean(semantics) && live === 'recommendation' && (
      confirmedType === 'recommendation' || confirmingProposal
    );
    if (stamp) stamp.hidden = !showLegacy;
    if (strength) {{
      strength.disabled = !showLegacy || (selected(eindoordeel) !== 'goedkeuren' && (!decision || decision.value !== 'approve'));
    }}
    if (semantics) semantics.hidden = !showSemantics;
    direction.forEach((node) => {{
      node.disabled = !showSemantics;
      if (!showSemantics) node.checked = false;
    }});
    strengthLevel.forEach((node) => {{
      node.disabled = !showSemantics;
      if (!showSemantics) node.checked = false;
    }});
  }};
  const update = () => {{
    fitSteps(true);
    const cleared = fitDecisions();
    const value = selected(eindoordeel) || (decision ? decision.value : '');
    if (decision && selected(eindoordeel)) {{
      if (value === 'goedkeuren') decision.value = 'approve';
      else if (value === 'goedkeuren_na_correctie') decision.value = 'revise';
      else if (value === 'afwijzen') decision.value = 'reject';
      else if (value === 'later_beoordelen') decision.value = 'later';
    }}
    const mapped = decision ? decision.value : value;
    const needsComment = mapped === 'reject' || mapped === 'revise' || value === 'afwijzen' || value === 'goedkeuren_na_correctie';
    const needsType = mapped === 'approve' || value === 'goedkeuren';
    if (commentField) commentField.hidden = !needsComment;
    if (comment) comment.required = needsComment;
    const hasType = !needsType || liveType();
    const hasComment = !needsComment || (comment && comment.value.trim());
    const hasSuitability = Boolean(selected(suitability));
    const needsRecommendationSemantics = needsType && liveType() === 'recommendation' && Boolean(semantics);
    const hasRecommendationSemantics = (
      !needsRecommendationSemantics
      || (Boolean(selected(direction)) && Boolean(selected(strengthLevel)))
    );
    const needsRelationReview = needsType && Boolean(relationAck);
    const hasRelationReview = !needsRelationReview || Boolean(relationAck && relationAck.checked);
    if (submit) {{
      submit.disabled = !value || !hasType || !hasComment || !hasSuitability || !hasRecommendationSemantics || !hasRelationReview;
      submit.textContent = 'Review opslaan en volgende';
    }}
    if (hint) {{
      if (cleared) hint.textContent = 'Je besluit past niet bij deze keuze en is leeggemaakt. Kies een besluit dat past.';
      else if (!value) hint.textContent = 'Kies een eindoordeel.';
      else if (!hasSuitability) hint.textContent = 'Kies of de passage geschikt is.';
      else if (needsType && !liveType()) hint.textContent = 'Bevestig eerst het type.';
      else if (needsRecommendationSemantics && !hasRecommendationSemantics) hint.textContent = 'Bevestig richting en sterkte van de aanbeveling.';
      else if (needsRelationReview && !hasRelationReview) hint.textContent = 'Controleer en bevestig de voorgestelde relaties.';
      else hint.textContent = '';
    }}
    updateStamp();
    fitSteps(false);
  }};
  eindoordeel.forEach((node) => node.addEventListener('change', update));
  typeAction.forEach((node) => node.addEventListener('change', update));
  suitability.forEach((node) => node.addEventListener('change', update));
  if (relationAck) relationAck.addEventListener('change', update);
  if (type) type.addEventListener('change', update);
  direction.forEach((node) => node.addEventListener('change', update));
  strengthLevel.forEach((node) => node.addEventListener('change', update));
  if (comment) comment.addEventListener('input', update);
  if (decision) decision.addEventListener('change', update);
  update();
}});
</script>
</body>
</html>
"""


def _session_warning() -> str:
    """Only authenticated page navigation renders session controls."""
    return '''<section class="session-warning" data-session-warning hidden aria-labelledby="session-warning-title">
  <span class="session-warning-clock" role="timer" aria-label="Resterende sessietijd" data-session-countdown></span>
  <div class="session-warning-message" role="alert" aria-atomic="true">
    <strong id="session-warning-title">Je sessie verloopt bijna</strong>
    <p data-session-warning-text></p>
  </div>
  <button class="btn-primary" type="button" data-session-renew>Blijf ingelogd</button>
</section>'''


def _nav(account: dict[str, Any] | None, current: str = "", *, include_care: bool = True) -> str:
    who = (
        f'<span class="who-name">{_esc(account.get("display_name") or account.get("username"))}</span>'
        f'<span class="who-roles"><span class="sr-only">rollen: </span>'
        f'{" · ".join(_esc(r) for r in account.get("roles") or [])}</span>'
        if account
        else "niet aangemeld"
    )
    rooms = [
        ("home", "/", "Mijn werk"),
        ("ingest", "/ingest", "Inleveren"),
        ("selection", "/source-selection", "Vorming"),
        ("review", "/review", "Review"),
        ("publish", "/publish", "Publicatie"),
        ("tree", "/tree", "Documenten"),
        ("settings", "/settings", "Instellingen"),
    ]
    links = []
    current_key = "settings" if current in {"settings", "accounts", "llm-settings", "about", "audit"} else current
    for key, href, label in rooms:
        current_attr = ' aria-current="page"' if current_key == key else ""
        links.append(f'<a href="{href}"{current_attr}>{label}</a>')
    links.append('<form method="post" action="/logout"><button class="quiet" type="submit">Uitloggen</button></form>')
    return f"""
    <div class="console-navigation">
    <header class="topbar">
      <a class="brand metis-brand" href="/" aria-label="Metis — V&amp;VN Data Services">
        <span class="metis-mark-frame">{_metis_mark()}</span>
        <span class="brand-copy">
          <strong>Metis</strong>
          <span>V&amp;VN Data Services</span>
        </span>
      </a>
      <button class="console-menu-toggle" type="button" data-console-menu hidden
              aria-expanded="false" aria-controls="console-menu-panel">Menu</button>
      <div class="console-menu-panel" id="console-menu-panel">
        <nav class="rooms">{"".join(links)}</nav>
        <select class="theme-picker" data-theme-picker aria-label="Weergave" hidden>
          <option value="light">Licht</option>
          <option value="dark">Donker</option>
          <option value="glass">Matglas</option>
        </select>
        <div class="who">{who}</div>
      </div>
    </header>
    {_session_warning() if account else ""}
    </div>
    {_care_companion(current) if account and include_care else ""}
    {_CONSOLE_NAV_END}
    """


def _care_companion(current: str) -> str:
    from src.care_companion_v1 import markup
    return markup(current)


def _task_links(topic: str) -> str:
    """Separate destinations, never embedded instructional or diagnostic UI."""
    return (
        '<nav class="task-secondary-nav" aria-label="Hulp en beheer">'
        f'<a href="/help/{_esc(topic)}">Uitleg bij deze taak</a>'
        '</nav>'
    )


def _review_location(
    console: OperationsConsole, snapshot_id: str, object_id: str | None = None, *, task: str = "",
) -> str:
    """Redirect only to a stored snapshot (and optional object), never raw form bytes."""
    envelope = console._envelope(snapshot_id)
    snap = quote(str(envelope["snapshot_id"]), safe="")
    task_query = f"&task={quote(task, safe='')}" if task in REVIEW_TASKS else ""
    if not object_id:
        return f"/review?document={snap}{task_query}"
    known = next(
        (
            row["object_id"]
            for row in console.snapshot_objects(envelope["snapshot_id"])
            if row["object_id"] == object_id
        ),
        None,
    )
    if known is None:
        raise ConsoleError("unknown_object")
    return f"/review?document={snap}&object={quote(str(known), safe='')}{task_query}"


def _document_list_window(rows: list[dict[str, Any]], *, q: str, page: int) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], int, int, int]:
    """Search the complete authorized collection and bound one page of 25."""
    query = q.strip()
    terms = query.casefold().split()
    matches = [row for row in rows if all(term in (
        str(row.get("title") or "") + " " + str(row.get("family") or "")
    ).casefold() for term in terms)]
    size = 25
    pages = max(1, (len(matches) + size - 1) // size)
    page = max(1, min(page, pages))
    start = (page - 1) * size
    return query, matches, matches[start:start + size], page, pages, start


def _document_list_page(rows: list[dict[str, Any]], *, q: str, page: int, path: str,
                        quiet_single_page: bool = False, show_search: bool = True,
                        page_params: dict[str, str] | None = None) -> tuple[list[dict[str, Any]], str]:
    """Bound rendered document lists; search the complete authorized collection."""
    query, matches, visible, page, pages, _start = _document_list_window(rows, q=q, page=page)
    links = []
    for number, label in ((page - 1, "Vorige"), (page + 1, "Volgende")):
        if 1 <= number <= pages:
            params = {**(page_params or {}), "q": query, "page": number}
            links.append(f'<a href="{path}?{_esc(urlencode(params))}">{label}</a>')
    form = f'''<form method="get" action="{path}" class="document-search">
      <label>Zoek documenten<input type="search" name="q" value="{_esc(query)}" placeholder="Titel of onderwerp"></label>
      <button class="btn-secondary" type="submit">Zoeken</button>
    </form>''' if show_search else ""
    controls = form + f'''<nav class="document-pagination" aria-label="Documentpagina’s">
      <span>{len(matches)} {"document" if len(matches) == 1 else "documenten"}{"" if quiet_single_page and pages == 1 else f" · pagina {page} van {pages}"}</span> {" · ".join(links)}</nav>'''
    return visible, controls


def _documents_search_chrome(rows: list[dict[str, Any]], *, q: str, page: int,
                             path: str = "/tree") -> tuple[list[dict[str, Any]], str, str, str]:
    """Documents-only search strip, result line, bottom pager and empty-search card."""
    query, matches, visible, page, pages, start = _document_list_window(rows, q=q, page=page)
    total = len(rows)
    clear = f'<a class="document-search-clear" href="{path}">Wis zoekopdracht</a>' if query else ""
    search = f'''<div class="document-search-strip">
      <form method="get" action="{path}" class="document-search">
        <div class="document-search-field">
          <label for="document-search-q">Zoek documenten</label>
          <p class="document-search-help" id="document-search-help">Zoekt op titel of onderwerp</p>
          <input id="document-search-q" type="search" name="q" value="{_esc(query)}" aria-describedby="document-search-help">
        </div>
        <button class="btn-primary" type="submit">Zoeken</button>
        {clear}
      </form>
    </div>'''
    if query and not matches:
        empty = (
            f'<div class="document-empty-card" role="status">'
            f'<h2>Geen documenten voor ‘{_esc(query)}’</h2>'
            f'<p>We zoeken op titel en onderwerp. Controleer de spelling of probeer een korter deel van de naam.</p>'
            f'<p><a class="btn-primary" href="{path}">Wis zoekopdracht</a>'
            f'<span class="document-empty-restore">Toont weer {"1 document" if total == 1 else f"alle {total} documenten"}</span></p>'
            f'</div>'
        )
        return visible, search, "", empty
    if query:
        noun = "document" if total == 1 else "documenten"
        result = f'<p class="document-result-line">{len(matches)} van {total} {noun} voor ‘{_esc(query)}’</p>'
    elif total:
        end = start + len(visible)
        noun = "document" if total == 1 else "documenten"
        result = f'<p class="document-result-line">Toont {start + 1}–{end} van {total} {noun}</p>'
    else:
        result = ""
    pager = ""
    if pages > 1:
        steps = []
        for number, label in ((page - 1, "Vorige"), (page + 1, "Volgende")):
            if 1 <= number <= pages:
                params = {"q": query, "page": number}
                steps.append(f'<a href="{path}?{_esc(urlencode(params))}">{label}</a>')
            else:
                steps.append(f'<span class="document-pagination-idle">{label}</span>')
            if label == "Vorige":
                steps.append(f'<span>Pagina {page} van {pages}</span>')
        pager = (
            '<nav class="document-pagination document-pagination-bar" aria-label="Documentpagina’s">'
            + "".join(steps) + "</nav>"
        )
    return visible, search + result, pager, ""


def _document_status(row: dict[str, Any]) -> str:
    from src.documents.document_status_ui_v1 import current_document_lifecycle_status
    lifecycle = current_document_lifecycle_status(str(row.get("snapshot_id") or "")) or {}
    return row.get("meaningful_status") or lifecycle.get("presentation_status") or row.get("status") or row.get("state") or ""


def _document_summary(row: dict[str, Any]) -> str:
    status = _document_status(row)
    return (f'<span class="doc-title">{_esc(row["title"])}</span>'
            f'<span class="meta">Versie {_esc(row["version"])} · {_esc(row.get("family"))} · '
            f'{_esc(row.get("class"))} · status <b>{_esc(_status_label(status))}</b></span>')


def _document_card_heading(row: dict[str, Any]) -> str:
    # A caller that prints the state on its own line directly below omits it here.
    status = "" if row.get("status_shown_below") else (
        f'<span>status <b>{_esc(_status_label(_document_status(row)))}</b></span>')
    return f"""
      <header>
        <p class="doc-title">{_esc(row["title"])}</p>
      </header>
      <p class="meta">
        <span>versie <b>{_esc(row["version"])}</b></span>
        <span>onderwerp <b>{_esc(row["family"])}</b></span>
        <span>klasse <b>{_esc(row["class"])}</b></span>
        {status}
      </p>
    """


def _semantic_selection_markup(source_text: str, selection_text: str) -> tuple[str, bool]:
    tokens = (selection_text or "").split()
    if not source_text or not tokens:
        return _esc(source_text), False
    pattern = re.compile(r"\s+".join(re.escape(token) for token in tokens))
    matches = list(pattern.finditer(source_text))
    if len(matches) != 1:
        return _esc(source_text), False
    match = matches[0]
    return (
        _esc(source_text[: match.start()])
        + '<mark class="broncontext-marked">'
        + _esc(source_text[match.start() : match.end()])
        + "</mark>"
        + _esc(source_text[match.end() :]),
        True,
    )


def _source_bound_fields_html(obj: dict[str, Any]) -> str:
    from src.vorming.source_bound_fields_v2 import KEY, FIELDS, bound_values
    record = (obj.get("metadata") or {}).get(KEY)
    if record is None:
        return ""
    from src.vorming.human_annotation_contract_v1 import FIELDS_VERSION
    if record.get("version") in {"source-bound-fields-v3", FIELDS_VERSION}:
        from src.vorming.source_bound_fields_v3 import FIELDS
    labels = {
        "actor_span": "Uitvoerder", "target_group_span": "Doelgroep", "scope_span": "Toepassingsbereik",
        "subject_span": "Onderwerp", "predicate_span": "Gezegde",
        "type_evidence_spans": "Bewijs voor type", "actor_of_scope": "Actor of doelgroep",
        "recommended_action": "Handeling", "action_object_or_goal": "Doel of object",
        "recommendation_evidence_span": "Aanbevelingsbewijs", "defined_term": "Gedefinieerde term",
        "definiens_span": "Definitie", "condition_span": "Voorwaarde",
        "condition_target": "Waarvoor geldt de voorwaarde", "exception_span": "Uitzondering",
        "exception_target": "Waarop geldt de uitzondering", "support_span": "Onderbouwing",
        "supported_object": "Onderbouwde uitspraak", "factual_claim_span": "Bevinding",
    }
    try:
        values = bound_values(record, text=str((obj.get("content") or {}).get("clean_text") or ""),
                              proposed_type=str(obj.get("proposed_object_type") or "unclassified"),
                              context=((obj.get("metadata") or {}).get("source_bound_context") or {}).get("entries") or [])
    except ValueError:
        return '<p class="muted" data-source-bound-fields-invalid>Het veldbewijs past niet meer bij deze passage. Opnieuw controleren is nodig.</p>'
    rows = []
    reasons = {"not_stated": "Niet expliciet vermeld", "uncertain": "Onzeker", "not_applicable": "Niet van toepassing"}
    for field in FIELDS:
        entry = record["evidence"][field]
        if entry.get("missing_reason") == "not_applicable" and field not in values:
            continue
        value = values.get(field)
        text = " / ".join(value) if isinstance(value, list) else value
        rows.append(f'<tr><th>{_esc(labels[field])}</th><td>{_esc(text or reasons.get(entry.get("missing_reason"), "Ontbreekt"))}</td></tr>')
    return ('<section data-source-bound-fields><h4>Bronbewijs bij het voorstel</h4>'
            '<table><tbody>' + ''.join(rows) + '</tbody></table></section>')


_REVIEW_DRAFT_SETS = {
    "suitability": frozenset(SUITABILITY_VALUES),
    "eindoordeel": frozenset(
        {"goedkeuren", "goedkeuren_na_correctie", "afwijzen", "later_beoordelen"}
    ),
    "documentpositie_action": frozenset({"dit_klopt", "andere_kop"}),
    "type_action": frozenset({"dit_klopt", "type_wijzigen"}),
}


_RECOMMENDATION_DIRECTION_VALUES = frozenset({"for", "against"})


_RECOMMENDATION_STRENGTH_LEVEL_VALUES = frozenset({"strong", "weak", "not_stated"})


def _sanitize_review_draft(draft: dict[str, Any] | None) -> dict[str, Any]:
    sanitized = {
        key: str(value or "")
        for key, value in (draft or {}).items()
        if key not in {"relation_choice", "source_discrepancy"}
    }
    if draft is not None and "relation_choice" in draft:
        choices = draft["relation_choice"]
        sanitized["relation_choice"] = (
            [str(value) for value in choices] if isinstance(choices, list) else []
        )
    from src.review.source_discrepancy_v1 import CATEGORIES
    reported = (draft or {}).get("source_discrepancy")
    sanitized["source_discrepancy"] = [str(v) for v in reported if str(v) in CATEGORIES] if isinstance(reported, list) else []
    if sanitized.get("discrepancy_error") not in {"", "source_discrepancy_requires_correction_or_rejection",
                                                 "source_discrepancy_invalid", "source_discrepancy_not_applicable"}:
        sanitized["discrepancy_error"] = ""
    closed_types = frozenset(CLOSED_OBJECT_TYPES) | frozenset(CLOSED_BOOM_TYPES)
    for key, allowed in _REVIEW_DRAFT_SETS.items():
        value = sanitized.get(key, "")
        sanitized[key] = value if value in allowed else ""
    confirmed = sanitized.get("confirmed_object_type", "")
    sanitized["confirmed_object_type"] = confirmed if confirmed in closed_types else ""
    direction = sanitized.get("recommendation_direction", "")
    sanitized["recommendation_direction"] = (
        direction if direction in _RECOMMENDATION_DIRECTION_VALUES else ""
    )
    strength_level = sanitized.get("recommendation_strength_level", "")
    sanitized["recommendation_strength_level"] = (
        strength_level if strength_level in _RECOMMENDATION_STRENGTH_LEVEL_VALUES else ""
    )
    return sanitized


def _review_conflict_html(
    conflict: bool,
    *,
    current: dict[str, Any] | None = None,
    draft: dict[str, Any] | None = None,
) -> str:
    if not conflict:
        return ""
    banner = (
        f'<div class="banner err" data-stale-write-conflict '
        f'data-error-code="{_esc(SNAPSHOT_OBJECT_WRITE_CONFLICT)}">'
        f"{_esc(ERROR_COPY[SNAPSHOT_OBJECT_WRITE_CONFLICT])}</div>"
    )
    diffs: list[str] = []
    if current is not None and draft is not None:
        passage = (current.get("metadata") or {}).get("review_passage") or {}
        current_suit = str(passage.get("suitability") or "")
        draft_suit = str(draft.get("suitability") or "").strip()
        if current_suit and current_suit != draft_suit:
            diffs.append(
                '<div data-diff-field="suitability">'
                f"<dt>Huidige geschiktheid</dt><dd>{_esc(current_suit)}</dd>"
                f"<dt>Jouw concept</dt><dd>{_esc(draft_suit)}</dd></div>"
            )
        current_eindoordeel = str(passage.get("eindoordeel") or "")
        draft_eindoordeel = str(draft.get("eindoordeel") or "").strip()
        if current_eindoordeel and current_eindoordeel != draft_eindoordeel:
            diffs.append(
                '<div data-diff-field="eindoordeel">'
                f"<dt>Huidig eindoordeel</dt><dd>{_esc(current_eindoordeel)}</dd>"
                f"<dt>Jouw concept</dt><dd>{_esc(draft_eindoordeel)}</dd></div>"
            )
    extra = ""
    if diffs:
        extra = (
            '<aside data-stale-write-differences>'
            "<p>Huidige verschillen ten opzichte van jouw concept:</p>"
            f"<dl>{''.join(diffs)}</dl></aside>"
        )
    return banner + extra


def _review_is_final(obj: dict[str, Any]) -> bool:
    from src.review.knowledge_object_state_v1 import FINAL_VALIDATION_STATUSES
    return (obj.get("governance") or {}).get("validation_status") in FINAL_VALIDATION_STATUSES


def _review_was_revised(obj: dict[str, Any]) -> bool:
    governance = obj.get("governance") if isinstance(obj.get("governance"), dict) else {}
    provenance = obj.get("provenance") if isinstance(obj.get("provenance"), dict) else {}
    return (
        governance.get("validation_status") == "needs_review"
        and bool(provenance.get("previous_object_version"))
    )


def _review_progress_summary(objects: list[dict[str, Any]]) -> dict[str, int]:
    """Read-only projection over the existing definitive review disposition."""
    rows = [obj for obj in objects if obj.get("object_type") != "document"]
    counts = {
        "total": len(rows),
        "done": 0,
        "approved": 0,
        "rejected": 0,
        "not_included": 0,
        "context": 0,
        "support": 0,
        "superseded": 0,
        "revised": 0,
    }
    for obj in rows:
        disposition = definitive_review_disposition(obj)
        if disposition["final"]:
            counts["done"] += 1
            review_status = str(disposition.get("review_status") or "")
            outcome = str(disposition.get("outcome") or "")
            if review_status == "rejected":
                counts["rejected"] += 1
            elif outcome == "approved":
                counts["approved"] += 1
            elif outcome == "excluded_with_reason":
                counts["not_included"] += 1
            elif outcome == "used_as_context":
                counts["context"] += 1
            elif outcome == "linked_as_support":
                counts["support"] += 1
            elif outcome == "superseded":
                counts["superseded"] += 1
        if _review_was_revised(obj):
            counts["revised"] += 1
    counts["open"] = counts["total"] - counts["done"]
    return counts


def knowledge_progress(objects: list[dict[str, Any]], *, review_path: str) -> dict[str, int] | None:
    """Denominator: current content_reviewable objects; superseded is shown apart."""
    if review_path == "boom":
        return None
    from src.review.knowledge_path_v1 import content_reviewable
    counts = {"total": 0, "done": 0, "superseded": 0}
    for obj in objects:
        if not content_reviewable(obj):
            continue
        counts["total"] += 1
        disposition = definitive_review_disposition(obj)
        if not disposition["final"]:
            continue
        if "superseded" in {str(disposition.get("outcome") or ""), str(disposition.get("review_status") or "")}:
            counts["superseded"] += 1
        else:
            counts["done"] += 1
    return counts


def count_scope_label(version: Any, *, revision: str = "", observed_at: str = "") -> str:
    """Counters belong to one read: document version plus revision, or the render instant."""
    parts = [f"Tellers voor versie {version}"] if str(version or "").strip() else ["Tellers"]
    if revision:
        parts.append(f"revisie {str(revision)[:12]}")
    elif observed_at:
        from datetime import datetime, timezone
        try:
            instant = datetime.fromisoformat(str(observed_at).replace("Z", "+00:00")).astimezone(timezone.utc)
            parts.append("peiltijd " + instant.strftime("%Y-%m-%d %H:%M UTC"))
        except ValueError:
            pass
    return " · ".join(parts) if len(parts) > 1 or revision or observed_at else ""


def _lane_total(
    objects: list[dict[str, Any]],
    *,
    review_path: str,
    lane: str,
    open_rows: list[dict[str, Any]],
) -> int:
    """Open duties plus already finished objects of the same lane.

    The task list only contains open work. The dashboard still reports how
    many objects of that lane are already afgerond. Only an approved or
    rejected review decision counts (#672/#700): source records and source-role
    decisions (label/context/excluded) are source handling; superseded is replaced.
    """
    from src.vorming.source_accountability_v1 import is_source_record
    open_ids = {str(obj.get("object_id") or "") for obj in open_rows}
    finished = 0
    for obj in objects:
        object_id = str(obj.get("object_id") or "")
        if not object_id or object_id in open_ids:
            continue
        if str(obj.get("object_type") or "") == "document" or is_source_record(obj) or role_of(obj).get("role") in {"label", "context", "excluded"}:
            continue
        if (obj.get("governance") or {}).get("validation_status") not in {"approved", "rejected"}:
            continue
        if review_duty_lane(obj, review_path=review_path, stage="first_review") != lane:
            continue
        finished += 1
    return len(open_rows) + finished


def _formation_incomplete_banner(console, snapshot_id: str, *, review_path, formation_fragments=None) -> str:
    """Keep unresolved formation visible alongside independent review work."""
    try:
        status = (console.processing_status(snapshot_id) if formation_fragments is None else
                  console.processing_status(snapshot_id, formation_fragments=formation_fragments))
    except ConsoleError:
        return ""
    if not status.get("formation_incomplete"):
        return ""
    path, label = (('/source-selection', 'Vormingsproblemen behandelen') if review_path == 'boom'
                   else ('/tree', 'Bekijk bewijs en downloads'))
    link = f'{path}?{urlencode({"document": snapshot_id})}'
    return ('<div class="banner warn" role="alert" data-formation-incomplete>'
            '<p><strong>Kennisvorming onvolledig.</strong> Zelfstandig geldige voorstellen kunnen worden beoordeeld. '
            'Publicatie is geblokkeerd.</p>'
            f'<p><a class="btn-secondary" href="{_esc(link)}">{label}</a></p></div>')


def _review_formation_notice(console, snapshot_id, read_inputs, *, review_path, document_source=None):
    """A passage observation never evaluates or implies document closure."""
    from src.review.review_passage_read_v1 import ReviewPassageInputs
    if read_inputs is None:
        return _formation_incomplete_banner(console, snapshot_id, review_path=review_path)
    if not read_inputs.envelope['_review_check_formation']:
        return ''
    if isinstance(read_inputs, ReviewPassageInputs):
        path = '/source-selection' if review_path == 'boom' else '/tree'
        link = path + '?' + urlencode({'document': snapshot_id})
        return ('<div class="banner" role="status" data-document-assessment="not_evaluated">'
                '<p>De vorming van dit document wordt apart beoordeeld. Je kunt hier deze passage beoordelen.</p>'
                f'<p><a class="btn-secondary" href="{_esc(link)}">Bekijk documentbeoordeling</a></p></div>')
    return _formation_incomplete_banner(console, snapshot_id, review_path=review_path, formation_fragments=document_source)
