# MET-371 · Vierogenbeleid en lokale imports

Change class: C
Promise: Bij het markeren van een kennisobject blijven de risicogegevens, de vereiste tweede beoordeling en de historische verificatie gelijk.
Proof: De proeven in tests/test_four_eyes_rules_v1.py toetsen dezelfde beleidsgevallen vóór en na de opruiming. De PostgreSQL-proef test_late_expired_worker_failure_requeues_instead_of_ending_command controleert dat een verlopen claim opnieuw beschikbaar komt.
Touches lifecycle invariants: no
Rewrite risk: none

[MET-371](https://linear.app/metis-phoenix/issue/MET-371) · [Registratie #1647](https://github.com/WilliamGomes41/Metis-DS/issues/1647)

## Afbakening

Het objectbeleid leest alleen governance en metadata. De risicomarkering kan daarom het eerder gevalideerde beleid hergebruiken. Volgens §6.3 van het protocol blijft inhoudelijk risico een advies. Voor historische vrijgaven blijft de oorspronkelijke regel gelden.

In `formation_checkpoint_v1` is de import van `datetime` altijd al uitgevoerd voordat de code een verlopen claim toetst. De tweede import vervalt.

## Behouden imports

De andere negen herhaalde namen staan op zelfstandig bereikbare paden. Het verwijderen van één import zou een naam ongedefinieerd kunnen laten. Daarom behouden we de lokale imports.

| Module | Zelfstandige paden |
| --- | --- |
| review_command_v1 | Compacte goedkeuring en interactiebewijs |
| workflow_chain_recovery_v1 | Huidige en historische herstelversies |
| source_processing_dispatch_v1 | Native claim en bestaande verwerking |
| attempt_diagnostics_v1 | Opgelost voorstel en oorspronkelijk voorstel |
| human_annotation_decision_tree_v1 | Annotatie verplicht en oude beslisboomroute geweigerd |
| human_annotation_v1 | Boomselectie en tekstselectie |
| semantic_transform_generic_v1 | Bronmapping en veldbewijs |

Er komt geen nieuwe CI-regel. Ruff F811 detecteert de herhaalde import na gebruik van de eerste binding niet.
