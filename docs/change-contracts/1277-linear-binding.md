# Koppeling GitHub #1277 aan Linear MET-191

Change class: C  
Rewrite risk: none  
Touches lifecycle invariants: no

Issue: #1277 (MET-191).

## Belofte

De bestaande GitHub-Linear-synchronisatie kan de feiten van #1277 naar MET-191 projecteren zodra deze koppeling op main staat.

## Wijziging

Eén koppeling `{"github_issue": 1277, "linear_issue": "MET-191"}` in `config/linear_github_sync.v1.json`.

## Wat gelijk blijft

De synchronisatie zelf, de andere koppelingen en alle productcode veranderen niet. Er is geen impact op protocol, schema, infrastructuur of afhankelijkheden.

## Bewijs

De repository-preflight laadt de configuratie, en de handoff-validator accepteert `Part of MET-191` alleen met deze koppeling.
