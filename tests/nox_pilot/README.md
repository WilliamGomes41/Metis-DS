# MET-361 · Technische vergelijking

Het [verslag](../../docs/change-contracts/1680-nox.md) onderscheidt de technische metingen van de nog uit te voeren menselijke beoordeling. Elke regel in final.json is één onafhankelijke combinatie van vraag en route. De fingerprint vergelijkt per vraag de opgeslagen status, veldinformatie, betekenis, sterktelabel en tijdelijke selectie na normalisatie van de lokale bronblok-ID. De browser controleert eerst het werkelijke blok, de rol, tekst en posities. De aanroepen in calls zijn uitsluitend verzoeken aan /raad/opdrachten. De lijst in controls.json komt uit de geslaagde JUnit-proeven.

Voer vanuit de repository `python -m pytest -q tests/test_nox_pilot.py` uit om de bewaarde metingen te controleren. Voor de samenvatting gebruik je `python tests/nox_pilot/decision.py`.

## Browserproef herhalen

Gebruik een schone checkout van de in plan.json vermelde commit. Kopieer deze map en tests/test_nox_pilot.py naar een aparte tijdelijke map met dezelfde indeling. Draai vanuit de checkout `bash /pad/naar/kopie/tests/nox_pilot/reproduce.sh`. Het script controleert de bronversie en schrijft de nieuwe metingen uitsluitend naar een tijdelijke uitvoermap. Vergelijk inhoud en uitkomsten. De tijden variëren per machine.

Gebruik de testomgeving uit [STACK_SETUP_BASELINE](../../docs/STACK_SETUP_BASELINE.md) met een geïsoleerde METIS_TEST_POSTGRES_DSN met CREATEDB, Chromium, Node met Playwright en de Python-testafhankelijkheden. Gebruik geen productiedata of sleutels. De proef gebruikt alleen fictieve voorbeelden op de lokale testserver. De browser krijgt de herkenningssimulatie uit tests/browser_nox_handsfree.cjs van de gemeten commit. De tijdelijke map bevat ook serverdiagnostiek. Deel geen ruwe logs.

Het meetblad bevat lege regels voor zes mogelijke deelnemers. De waardering is −1 voor ongunstig, 0 voor neutraal en 1 voor gunstig. Hinder loopt van 0 voor geen hinder tot 4 voor een onderbreking. Laat niet gemeten waarden leeg.
