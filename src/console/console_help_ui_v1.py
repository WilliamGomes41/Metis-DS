"""Task help, console documentation and public release notes."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from src.console.console_accounts_ui_v1 import login_brand
from src.console_error import ConsoleError
from src.console_presentation_v1 import _esc, _nav, _page
from src.console_release_v1 import console_release
from src.review.review_task_copy_v1 import REVIEW_TASK_COPY
from src.settings.metis_dictionary_ui import render as render_metis_dictionary


def install_task_instructions(app: FastAPI, *, require: Callable[[Request], dict[str, Any]]) -> None:
    @app.get("/help/{topic}", response_class=HTMLResponse)
    def task_instructions(request: Request, topic: str) -> str:
        account = require(request)
        individual_title, individual_help = REVIEW_TASK_COPY["contextual"]
        batch_title, batch_help = REVIEW_TASK_COPY["batch"]
        topics = {
            "ingest": ("Document inleveren", "/ingest", """
              <h2>Documentgegevens</h2><p>Lever HTML, PDF of een vastgelegde beslisboom aan.
              Gebruik het versienummer van het brondocument en de publicatiedatum uit het colofon.
              Kies bij een opvolgende bronversie het bestaande document.</p>
              <h2>Beoordelaars</h2><p>De verantwoordelijke beoordelaar kan de uploader zijn als die bevoegd is.
              De gekozen reviewvorm bepaalt de aanvullende deelname; bestaande onafhankelijke
              controles blijven gelden. Bij bestaande reviewregels mag de uploader niet de enige reviewer zijn.</p>
              <h2>Verwerking</h2><p>Bij een richtlijn bevestig je de inhoudsopgave en annoteer je de bron. Rond Documentcontrole af en kies ‘Afronden en bouwen’.
              Bij een beslisboom start of hervat je de verwerking op de documentkaart in Vorming. De diagnose staat in Inzicht.</p>"""),
            "review": ("Beoordelen", "/review", f"""
              <h2>{individual_title}</h2><p>{individual_help}</p>
              <h2>{batch_title}</h2><p>{batch_help}</p>
              <h2>Bron en betekenis</h2><p>Controleer de passage met de oorspronkelijke bron en de relevante context.
              Metis doet een voorstel; jij bepaalt wat met de passage gebeurt.
              Een zelfstandige passage is begrijpelijk zonder de rest van het document.
              Een definitie legt een begrip uit; een toelichting beschrijft of verklaart iets;
              een advies zegt wat iemand zou moeten doen. De kop van een richtlijn is al bevestigd in de inhoudsopgave. Controleer het type van het kennisobject.</p>
              <h2>Richting en sterkte</h2><p>Neem de sterkte over uit de oorspronkelijke richtlijn.
              Kies Sterk of Zwak alleen als de bron dit expliciet vermeldt.
              ‘De werkgroep adviseert’ is geen sterkteaanduiding. Een klinische voorwaarde maakt een advies
              niet automatisch zwak. Kies Niet vermeld in de bron wanneer geen sterkte wordt genoemd.</p>
              <h2>Beslisboom</h2><p>Een pad beschrijft de route of resultaatbundel. Een pad is zelf geen advies. Een knoop is een vraag, beslispunt of scorelijstitem;
              een uitkomst is het afsluitende advies. Een route bestaat uit opeenvolgende stappen: een verbinding legt één stap van een onderdeel naar het volgende vast. Controleer de voorwaarden en verbindingen met de bron.</p>
              <h2>Voortgang en selecties</h2><p>Afwijzen, context, onderbouwing en gemotiveerd niet opnemen
              tellen als afhandeling. Passageaantallen en aantallen handelingen kunnen overlappen.
              Controleer iedere passage voordat je een selectie bevestigt; dezelfde kop of hetzelfde type
              betekent niet dat passages hetzelfde zeggen. Geen beschikbaar werk betekent niet dat publicatie mogelijk is.</p>
              <h2>Voorstellen uit verwerking</h2><p>PDF-fragmenten kunnen standaard het type Knoop hebben gekregen bij het inlezen. Dit is geen inhoudelijke classificatie. Opsommingen kunnen automatisch gegroepeerd zijn als resultaatbundel, met afzonderlijk afgesplitste uitkomsten. Bepaal het juiste type aan de hand van de bron.</p>
              <h2>Broncontrole</h2><p>Bronbinding bewijst niet dat alle noodzakelijke context is herkend. Controleer ook de oorspronkelijke bron.</p>
              <h2>Reviewdeelname</h2><p>Archiveren bewaart historie. Een verplichte plek blijft open tot vervanging. De vervanger beoordeelt zelf; geldig werk van anderen blijft behouden. Vervang de primaire reviewer in één handeling.</p>
              <h2>Correctie en bronrol</h2><p>Een correctie maakt een nieuw voorstel voor beoordeling.
              Open voor een correctie ‘Aanpassen in de kaart’, wijzig de annotatie en bouw de gewijzigde versie via Documentcontrole.
              Alleen de geselecteerde passage wordt met het beoordelingsformulier beoordeeld. Metis doet relationele voorstellen; bevestig alleen relaties die volgens de bron bij deze passage horen. Een voorwaarde verandert de sterkte van een aanbeveling niet.
              Koppel een bronlabel of context alleen aan passages waarvoor het aantoonbaar geldt.
              Controleer daarbij ook tabellen en kolommen. Nabijheid alleen is onvoldoende.</p>"""),
            "publish": ("Publiceren", "/publish", """
              <h2>Publicatiebesluit</h2><p>De review, bronafhandeling en publicatiecontroles moeten gereed zijn.
              Metis controleert deze voorwaarden opnieuw bij het besluit. Afgeronde review betekent
              niet automatisch dat het document gepubliceerd kan worden.</p>
              <h2>Beschikbaarheid</h2><p>Een historische publicatie kan vervangen, ingetrokken of niet actief zijn.
              Na intrekking wordt een oudere versie niet automatisch opnieuw actief.</p>"""),
            "documents": ("Documenten", "/tree", """
              <h2>Documentbeheer</h2><p>Zoek een document en open de beschikbare taak.
              Gepubliceerde versies blijven ongewijzigd. Een wijziging van documenttype kan een nieuwe
              beoordeling of verwerking vereisen. Open de annotatiewerkplek voor een richtlijn. Een beslisboom start of hervat je in Vorming. Bewijs en downloads staan bij de documentversie.</p>"""),
        }
        if topic not in topics:
            raise ConsoleError("unknown_document")
        title, back, content = topics[topic]
        return _page(f'{_nav(account, "settings")}<section class="room">'
                     f'<h1>Uitleg: {_esc(title)}</h1>{content}'
                     f'<p><a href="{back}">Terug naar {_esc(title)}</a></p></section>',
                     title=f'Uitleg: {_esc(title)} — Metis')


def install_console_info(app: FastAPI, *, require: Callable[[Request], dict[str, Any]]) -> None:
    @app.get("/over-console", response_class=HTMLResponse)
    def about_console(request: Request, section: str = "start",
                      q: str = Query(default="", max_length=200), model: str = "") -> str:
        account = require(request)
        try:
            explanation = render_metis_dictionary(_esc, section=section, query=q, model_id=model)
        except ValueError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return _page(
            f"""
            {_nav(account, "about")}
            {explanation}
            """,
            title="Metis uitgelegd — V&amp;VN Data Services",
            stylesheets=("metis-explained.css",),
            main_id="uitleg-inhoud",
        )

    @app.get("/wat-is-nieuw", response_class=HTMLResponse)
    def release_notes() -> str:
        release = console_release()
        technical = ""
        if "build" in release:
            issued = release["release_date"] or "Nog niet vastgesteld"
            technical = f"""
              <details>
                <summary>Technische informatie</summary>
                <dl>
                  <dt>Build</dt><dd>{release['build']}</dd>
                  <dt>Commit</dt><dd><code>{release['commit'][:12]}</code></dd>
                  <dt>Releasedatum</dt><dd>{_esc(issued)}</dd>
                </dl>
              </details>"""
        changes = ''.join(f'<li>{_esc(change)}</li>' for change in release['changes'])
        return _page(f"""
            <section class="room login-card">
              {login_brand()}
              <h1>Wat is nieuw?</h1>
              <p>{_esc(release['label'])}</p>
              <ul>{changes}</ul>
              {technical}
              <p><a href="/">Terug naar Metis</a></p>
            </section>""", title="Wat is nieuw? — Metis", light=True)
