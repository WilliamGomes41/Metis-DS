# MET-420 · Tijdelijke uitval bij het controleren van een annotatiesessie

Change class: B
Promise: Bij uitval van de identiteitsdienst kunnen reviewers na herstel opnieuw lezen of delen met behoud van hun selectie.
Proof: De [vier proeven](1745-agent-proof.json) toetsen de tien HTTP-routes en het herstelpad in Chromium.
Touches lifecycle invariants: no
Rewrite risk: none

[Linear](https://linear.app/metis-phoenix/issue/MET-420) · [GitHub #1745](https://github.com/WilliamGomes41/Metis-DS/issues/1745)

## Fout en herstel

Bij een gesimuleerde storing tijdens de sessiecontrole op basis `9f42bf54` gaven de zes leesroutes 409 en delen 422.
De editor vroeg daardoor om opnieuw openen of om de selectie te controleren. De drie overige documentacties gaven al 503.

De bronroutes vertalen `workflow_identity_unavailable` naar 503 vóór toepassing van hun eigen standaardstatus.
Ze delen de bestaande beslissingen voor sessie en rechten via `annotation_error_status`.
De routes behouden hun JSON, cachebeleid en eigen regels voor ontbrekende gegevens, versieconflicten en validatie.
De sessiecontrole blijft vóór de domeinoperatie staan. Autorisatie, opslag, Entra, Nox en de editor blijven ongewijzigd.

## Tegenproeven

Na intrekking van de rol blijft toegang geweigerd. Een ontbrekende sessie vereist opnieuw aanmelden.
Bij uitval blijft de sessiecookie bestaan en start de aangevraagde operatie niet.
De browserproef onderbreekt alleen de sessiecontrole bij zoeken en delen. De reviewer probeert bewust opnieuw.
Dezelfde opdracht verhoogt de revisie van beide betrokken kaarten precies één keer. De derde kaart blijft ongewijzigd.
