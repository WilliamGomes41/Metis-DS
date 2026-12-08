# Een interne leesfout bij publicatie blijft zichtbaar

Change class: B
Promise: Een mislukte leesoperatie bij publicatiegereedheid geeft één foutuitkomst en één aanroep met de oorspronkelijke dossiercontext.
Proof: Via de publieke readinessprojectie wordt bij elk van vier leesoperaties een interne TypeError opgewekt. De uitkomst bevat de bestaande foutcode en sluit vrijgave uit. De bestaande tests voor reguliere dossiers en de geautoriseerde publicatie blijven gelden.
Touches lifecycle invariants: no
Rewrite risk: none

De publicatieprojectie leest objecten, reviewbesluiten, bronfragmenten en dispositieconflicten. De productieaanroepers geven de al ingelezen context aan deze lezers door. De projectie behandelt een leesfout via de bestaande uitkomst `readiness_authority_unavailable`. De vrijgavevoorwaarden en de opslag van publicaties worden door hun bestaande domeinoperaties afgehandeld.
