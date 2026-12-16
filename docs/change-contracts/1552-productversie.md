# Productversies vanaf Metis 2.0.0

- **Change class**: B
- **Promise**: Bij aanmelding en gebruik zien medewerkers dezelfde productversie. Support kan de build en commit afzonderlijk opzoeken onder Wat is nieuw.
- **Proof**: tests/test_console_release_v1.py en tests/test_wave_c_deploy_packaging.py
- **Touches lifecycle invariants**: no
- **Rewrite risk**: none

William kiest op 16 december 2026 voor generatie 2. Dit vervangt de koppeling aan Athena en het versienummer uit [het eerdere contract](console-version-and-sign-in.md). De keuze zegt niets over activering van Athena. Versies van documenten, API-contracten, opslag en publicaties blijven ongewijzigd.

## Beheer

De releaseverantwoordelijke beheert uitsluitend `config/console_release.json`. Gebruik drie gehele getallen zonder voorloopnullen. Verhoog het eerste bij incompatibele productwijzigingen, het tweede bij compatibele uitbreidingen en het derde bij reparaties. Zet lagere posities terug op nul. Schrijf bij elke nieuwe versie eigen gebruikersgerichte wijzigingen. De datum is de afgesproken releasedag in Nederland (JJJJ-MM-DD), of null tijdens voorbereiding. Leg de datum vóór publicatie via een beoordeelde PR vast. Een merge activeert geen release.

ZIP en container gebruiken het aantal eerste-oudercommits van de volledige doelhistorie als buildnummer. De volledige SHA blijft de technische identiteit. De console leest alleen de verpakte gegevens. Bij ontbrekend of afwijkend buildbewijs verschijnt geen verzonnen versie. Voor herstel van een oud pakket geldt de oude nummering. Hergebruik het oorspronkelijke image op digest.

## GitHub-release na afzonderlijk akkoord

Gebruik een schone checkout van de goedgekeurde exacte main-SHA met groene CI. Controleer dat de tag en release nog vrij zijn. Controleer de notities met `TZ=Europe/Amsterdam python -m scripts.console_release_notes v2.0.0 "$release_sha"`. Stop bij een fout. Het commando controleert tag, datum, checkout en ongewijzigde configuratie en schrijft alleen de notities naar stdout.

Na akkoord voor publicatie maak je met `git tag -a v2.0.0 "$release_sha" -m "Metis 2.0.0"` de tag. Push uitsluitend deze tag zonder force. Controleer op GitHub dat de tag naar de goedgekeurde SHA verwijst. Gebruik `gh release create v2.0.0 --verify-tag --title "Metis 2.0.0" --notes-file "$notes_file"` met de eerder gecontroleerde uitvoer. Vervang bij latere releases de versie overal door de gekozen productversie. Verplaats een bestaande tag nooit. Controleer na uitrol de SHA en product_version via /health en build en releasedatum via Wat is nieuw. Azure blijft onder het afzonderlijke deploymentprotocol vallen.
