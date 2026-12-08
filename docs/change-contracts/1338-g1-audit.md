# Actieve mergebescherming controleren

Change class: C
Promise: GitHub Actions vergelijkt G1 dagelijks, op verzoek op main en bij een wijziging van het beleid op main met de vastgelegde regels.
Proof: Dezelfde validator keurt de gemeten oude instellingen af en accepteert de beoogde G1-snapshot. De workflowtest voert de controlestap ook uit bij een geweigerde of onvolledige API-uitlezing.
Touches lifecycle invariants: no
Rewrite risk: none

De projectlead volgt mislukte runs van **Audit main merge policy** op via GitHub Actions. Controleer bij ingebruikname of de geplande run de volledige snapshot kan lezen en de projectlead de Actions-melding ontvangt. Ontbrekende gegevens maken de run rood. Gebruik het herstelpad uit [#1135](1135-single-required-test.md) bij een bevestigde afwijking.
