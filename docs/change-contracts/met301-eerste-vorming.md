# MET-301 · activering na eerste vorming

Class C. Rewrite risk: none. De bestaande beslissing, transactie en opgeslagen
inhoud blijven gelijk. De nulmeting gebruikt
`131685bb774b3081c5389345a7f56075de1120be` na #1531.

## Afbakening en keuze

Een vindplaats is een directe private attribuuttoegang in de Python-AST.
Een naam telt eenmaal per rij, ook als zij herhaald wordt gebruikt. De telling
voor heel src is de ruwe scan op de naam `console`. Voor de afgesplitste
functies tellen ook leden op hun parameter `self`. Methoden binnen
consoleklassen zoals `OperationsConsole.ingest` vallen buiten de operatietelling.
De cijfers zeggen niets over uitvoeringsfrequentie, dynamische toegang,
aliassen of alle indirect geraakte domeinen.

| Productieaanroeper → operatie | Vindplaatsen voor → na | Namen voor → na |
| --- | ---: | ---: |
| `_review_with_follow_up` → `first_review_v1.apply_review_decision` | 13 → 13 | 8 → 8 |
| `correct_source_bound_object`, `_source_repair`, `_merge_repair` → `object_correction_v1.correct_object` | 7 → 7 | 6 → 6 |
| `ingest` → `receive_document` | 1 → 1 | 1 → 1 |
| `receive_document` → `register_source` | 5 → 4 | 4 → 3 |
| `receive_document` → `process_initial_source` | 13 → 16 | 9 → 12 |
| `process_initial_source` → `_activate` | 10 → 0 | 8 → 0 |
| `_activate` → `_assert_current` (tweemaal) | 1 → 0 | 1 → 0 |
| Eerste vorming inclusief lokale hulpfuncties | 24 → 16 | 13 → 12 |
| Ontvangst, registratie en eerste vorming samen | 43 → 33 | 16 → 15 |
| Heel src, uitsluitend `console._…`, 61 bestanden | 426 → 416 | |

De [evaluatie van MET-299](met299-evaluatie.md) beschrijft de bredere keten
voor Review en correctie. Hier vergelijken we uitsluitend de directe functies
die via `_apply_review_decision` en `_correct_object_revision` gebonden zijn.
Activering heeft evenveel verschillende private namen als de eerste beoordeling,
met een duidelijke transactiegrens. Daarom begint de proef daar.

De drie aanroepen naar activering en geldigheidscontrole geven geen volledige
console meer door. De aanroeper bindt de bestaande operaties. De controles
voor een gereserveerde poging worden pas gebonden na voorbereiding en uitgevoerd
binnen de herverwerkingstransactie. Zonder reservering blijft het schrijfslot
gelden. De verse lezingen vóór en na broncontrole blijven afzonderlijk nodig.

De enige verdwenen private **naam** op de route is `_receipt`. Acht
vindplaatsen gebruiken nu de kopieerfunctie van documentregistratie direct.
De overige twee vindplaatsen verdwijnen door één lezer aan de activering
te geven. De console houdt de oude ingang voor andere aanroepers. De
voorbereiding kent nog twaalf verschillende private leden.

## Herhalen

Voer dit uit op beide versies vanuit de repository. De laatste kolom per
functie toont aanroepen met de console als eerste positionele argument.

```bash
python - <<'PY'
import ast
from pathlib import Path

total, files, route = 0, 0, []
for p in sorted(Path("src").rglob("*.py")):
    tree = ast.parse(p.read_bytes())
    def private(node, names):
        return [a.attr for a in ast.walk(node) if isinstance(a, ast.Attribute)
                and isinstance(a.value, ast.Name) and a.value.id in names and a.attr.startswith("_")]
    hits = private(tree, {"console"})
    total += len(hits)
    files += bool(hits)
    intake = p.stem in {"initial_formation_v1", "document_intake_v1", "document_registration_v1"}
    if intake:
        route += hits
        print(p, len(hits), len(set(hits)))
    for f in tree.body:
        if isinstance(f, ast.FunctionDef) and (intake or f.name in {"correct_object", "apply_review_decision"}):
            attrs = private(f, {"self", "console"})
            calls = [ast.unparse(c.func) for c in ast.walk(f) if isinstance(c, ast.Call) and c.args
                     and isinstance(c.args[0], ast.Name) and c.args[0].id in {"self", "console"}]
            print(f.name, len(attrs), len(set(attrs)), calls)
print("route", len(route), len(set(route)), "src", total, files)
PY
git grep -nE '_apply_review_decision|_correct_object_revision|receive_document\(|process_initial_source\(' -- src
```

## Verificatie en vervolg

`tests/test_initial_formation.py` controleert de publieke upload bij Durable
en Azure met gesimuleerde Blob-opslag. Een weigering na voorbereiding en een
onderbroken schrijfactie mogen geen objecten of Review-gebeurtenissen achterlaten.
Herhaalde ontvangst mag geen nieuwe poging starten. De verwerkingstest
`tests/test_bounded_processing_lifecycle.py` onderzoekt gelijktijdige wijzigingen,
verlopen pogingen en herstel. `tests/test_vsa_f2_semantic_replay.py` bewaakt
afscherming van de interne replay-inhoud bij ontvangst.

Volgende kandidaat is de reservering in `process_initial_source` met
`existing_registration` en `create_registration`. Onderzoek daarna de
mutatiegrens van Review en de revisiecontrole bij correctie. Gebruik de ruwe
naamtelling nog niet als CI-grens. Een alias kan die telling verlagen terwijl
het contract gelijk blijft. Bewaak gericht de publieke weigering en rollback.
