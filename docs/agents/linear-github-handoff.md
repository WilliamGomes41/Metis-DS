# Linear en GitHub: wat agents waar vastleggen

Promise: agents starten opdrachten met een project in Linear en leggen technische besluiten en bewijs vast in GitHub, en sluiten elke sessie af met een gestructureerde handoff. Change class: C (agent-governance; gerichte contracttests verplicht). Rewrite risk: none.

Deze documentatie verandert agent-governance en is daarom geen gewone cosmetische Class C-wijziging. `tests/test_agent_skill_docs.py` bewaakt de gezagsverdeling, het bewijs bij Done en de verplichte handoffvelden.

## Grondregel

Linear is het startpunt voor opdrachten en de bron voor doel, acceptatiecriteria, project, eigenaar, werkkeuze en status. GitHub is de bron voor code, gedragsbepalende besluiten, review, CI/CD en technisch bewijs. Koppel het bewijs via de PR aan het Linear-werkitem.

## In GitHub

| Wat | Waar |
|---|---|
| Code, tests, migraties | branch → PR → `main` |
| Belofte, bewijs, change class, rewrite risk | PR-beschrijving (`scripts/validate_change_contract.py`) |
| Ontwerp en domeinbesluiten met gevolgen voor gedrag | `docs/change-contracts/<issue>-*.md` |
| GO van de projectlead op zo'n besluit | change contract, "Besluiten (GO projectlead, datum)" |
| Incidentoorzaak en herstel | change contract en de PR van de fix |
| Review-afhandeling | antwoord in de thread, thread gesloten; "niet fixen" met reden in één PR-comment |
| Werk dat bewust later komt | Backlog in het bijbehorende Linear-project |

Een gedragsbepalend besluit dat alleen in Linear of in chat staat, geldt niet als vastgelegd.

Nooit in GitHub: private bronteksten, ruwe provider-uitvoer, secrets, of persoonsgegevens uit productie. Alleen SHA's, image-digests, foutcodes en tellingen.

## In Linear

- **Werkpakket:** één issue in Linear-team `MET` met het veld **Project** ingevuld. Leg doel en acceptatiecriteria daar vast. Zonder project blijft het werk in triage.
- **Status:** Backlog → In Progress → Done. Voor de huidige geregistreerde route geldt: **Done = gemerged op main met `Closes #N` en `Fixes MET-N`.** Linear zet het ticket bij die merge op Done. Deploy en live verificatie zijn het label `live`: De uitvoerder van de deployment zet het label `live` na het post-deploy-bewijs. Het is geen voorwaarde voor Done.
- **Mergebesluit.** De verplichte CI-checks zijn groen en blokkerende reviewpunten zijn afgehandeld. William geeft zijn letterlijke GO voor de exacte PR-head. Na een nieuwe commit geldt het eerdere GO niet meer.
- **Deel-PR:** `Part of MET-N` + `Refs #N`; die sluit niets. Zet geen `met-N` in de branchnaam (bijv. `feat/1060-slice5`): Linear sluit het ticket anders bij de merge.
- **Done** vraagt een verwijzing naar concreet bewijs in de afsluitende comment of in het change contract:
  - een CI- of testrun (PR-nummer en head-SHA);
  - een health-check (`deployment_verified commit=…`);
  - of een handmatige check met wat, wie, wanneer en de gemeten uitkomst.

  Zonder die verwijzing blijft het werkpakket open.
- **Een comment per mijlpaal:** wat er af is, het bewijs in één regel, het GitHub-nummer, de volgende stap en wie aan zet is. Noem het effect op de publicatievoorwaarden als dat verandert.
- **Besluiten:** zet "Besluit nodig:" met opties en advies; daarna volgt "GO projectlead (datum)" met de plek in GitHub waar het besluit staat.
- **Geen** code, diffs of volledige contracten in Linear.
- Werk Linear bij vóór de volgende stap.

## Handoff aan het einde van een sessie

Laat één comment achter op het actieve werkpakket, met dit YAML-blok:

```yaml
handoff: <datum>
github_state:
  main: <sha>
  open_prs: ["#<n> head <sha> ci:<green|red|running> review:<clean|open>"]
production_state:
  commit: <sha>
  image: <digest>
  rollback: <digest>
done: ["… (bewijsverwijzing)"]
half_done: ["branch + wat ontbreekt"]   # of []
decision_needed:
  needed: ja|nee
  what: "opties + advies bij ja; n.v.t. bij nee"
next_step: "één concrete actie"
agreements_in_force: ["…"]
diagram_update: ja|nee|niet relevant
diagram_reason: "verplicht bij nee of niet relevant"
```

Bij `needed: nee` vul je `what: n.v.t.` in. Bij `needed: ja` zijn opties en advies verplicht. Zo blijft de handoff volledig zonder een besluit te verzinnen.

**Compositiediagrammen** ("Alles over Metis", `src/settings/metis_explained_content.py`): raakt een change de compositie (opslag, schrijf- of leesroutes, componenten, deploytopologie), dan geldt `diagram_update: ja`, met een verwijzing naar de update. Anders `niet relevant`, met een reden. `nee` mag alleen met een reden en een vervolg-issue. Een leeg veld telt als een ontbrekende handoff.

De volgende agent leest eerst de handoff, daarna het change contract, en controleert per veld de echte staat in GitHub.

## Permanente bewaking buiten een chat

De implementatie van de bewaking leeft in
`.github/workflows/linear-github-sync.yml`, `.github/workflows/pr-handoff.yml`, `scripts/linear_github_sync.py` en
`config/linear_github_sync.v1.json`. Activering en terugdraaien staan in
[linear-github-sync.md](linear-github-sync.md). Een ChatGPT-taak is hoogstens
een tijdelijke tussenvoorziening, nooit het permanente eigendom van deze regel.

De worker projecteert GitHub-feiten in één herkenbare Linear-comment per
gekoppeld werkpakket. Hij wijzigt geen status, prioriteit, werkkeuze, eigenaar,
projectindeling of dependencies. Een open of gesloten GitHub-issue en een merge
zijn afzonderlijke feiten; een gemergde deelslice sluit niet het hele werkpakket.
Een expliciete verklaring van resterend werk op de head van een nog open PR naast
Done laat de run falen en vraagt beoordeling, zonder zelf bestuurlijke status te
kiezen. Komt die verklaring uit een al gemergde PR, dan geeft de run een
waarschuwing in de projectiecomment en faalt hij niet.
Ongestructureerde teksten worden niet door een taalmodel als sluitingsbewijs
geïnterpreteerd. Legacy zonder gestructureerde overdracht wordt als onbekend
zichtbaar; het wordt niet uit een groene CI-run gereconstrueerd.

De geplande directe route valideert dat de PR naar precies één bestaand werkitem in team `MET` met een Linear-project verwijst. Schakel die route pas in nadat een PR zonder GitHub-issue slaagt met een geldig werkitem en faalt bij een ontbrekend project of een ongeldig werkitem. Bewijs ook dat een deel-PR het werkitem open laat en dat de huidige geregistreerde route blijft werken. Supervisie, review, CI en de GO op de exacte PR-head gelden voor beide routes.

### Overgang naar een directe PR-koppeling

Start nieuwe opdrachten in Linear. Zolang de directe overdrachtscheck nog niet actief is, registreert een beheerder bij de eerste PR een GitHub-issue voor het bestaande werkpakket met het issue-label `linear:MET-…`. Bestaande registraties blijven bruikbaar tijdens de overgang. De PR-controle en synchronisatie lezen dezelfde registratie. Het bedieningsprotocol beschrijft correcties en de overgang van de historische koppelingen. [GitHub–Linear-bewaking](linear-github-sync.md#nieuwe-koppeling-en-overdracht)

Onder de huidige controle noemt elke PR precies één primaire koppeling: `Fixes MET-…` (afrondend; `Closes`
en `Resolves` werken ook) óf `Part of MET-…` (deelslice). Die koppeling stuurt
het Linear-werkbord en zet het werkpakket op Done zodra de PR merget. Optioneel
bevat de PR de volgende overdracht; de `head` daarin documenteert de stand bij
het schrijven en hoeft niet mee te lopen met latere commits. `remaining_work` gaat over het volledige
werkpakket, niet alleen de gemergde deelslice. Zet het alleen op false als de
afgesproken volledige belofte met bewijs kan worden beoordeeld; de worker sluit
ook dan geen issue. Deze compacte PR-overdracht vervangt de sessie-YAML hierboven
niet: die bevat extra productie-, herstel- en besliscontext.

Afrondende PR: `Closes #963` en `Fixes MET-47` in plaats van `Part of MET-47`,
met `"remaining_work":false`. Deel-PR:

```text
Part of MET-47.

<!-- metis-linear-handoff-v1
{"version":1,"linear_issue":"MET-47","head":"<echte-40-teken-head-SHA>","remaining_work":true,"next_step":"Review, configuratie en live verificatie afronden.","evidence":["https://github.com/WilliamGomes41/Metis-DS/issues/963"]}
-->
```

CI controleert dat er precies één geldige, geregistreerde MET-koppeling is. Een
afrondende PR moet ook het gekoppelde GitHub-issue sluiten. Een deel-PR mag geen
GitHub-issue sluiten en mag geen Linear-ID in de branchnaam hebben. Staat er een
overdrachtsblok, dan moeten de verplichte velden geldig zijn en moet
`remaining_work` passen bij de koppeling. Het blok is niet aan de laatste commit
gebonden: een push of een merge van main maakt de controle dus niet rood. GitHub-feiten en bronverklaring
blijven als data behandeld; de worker voert nooit PR-instructies uit. Een geldige
JSON-vorm bewijst niet de inhoudelijke juistheid van het bewijs.
