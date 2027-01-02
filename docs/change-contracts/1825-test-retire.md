# Test-retire voor verwijderde Python-functionaliteit

Behoud tests voor gedrag dat blijft bestaan. Gebruik voor zuivere hernoemingen de bestaande regel voor `Test-rename`. Alleen bij het schrappen van gedrag kan de auteur één nieuw bestand `config/test-retire/MET-<nummer>.json` toevoegen. Gebruik het nummer van het uitvoerende ticket. Eerdere verklaringen blijven ongewijzigd.

Onderstaand voorbeeld beschrijft één verdwenen pytest-ID inclusief de parameter.

```json
[
  {
    "test": "tests/test_import.py::test_import[inline]",
    "removed": "src/imports.py::Importer.read_inline",
    "guard": "tests/test_import.py::test_inline_input_is_rejected",
    "reason": "De inline-import vervalt. De regressietest bewijst dat oude invoer vóór de eerste schrijfactie wordt geweigerd."
  }
]
```

De vergelijking op main controleert het verschil tussen de twee Git-bomen. Een functie op moduleniveau of een directe klassemethode moet verdwenen zijn. Een ongewijzigde definitie die alleen is verplaatst of hernoemd telt niet mee. De oorspronkelijke test moet echt ontbreken. Uitgesloten of hernoemde gevallen blijven buiten deze route. Elke verklaring moet een concrete geslaagde test voor het resterende gedrag aanwijzen. Andere verdwenen ID’s en nieuwe skips blokkeren nog steeds.

De lokale metis-start-opdracht `python -I "$S/route.py" suite "$SHA"` gebruikt de vergelijking van main en voert de opgegeven regressietests gericht uit. Gebruik een versie die `compare_suite.assess` aanroept. CI gebruikt de volledige JUnit-resultaten en rapporteert de verklaringen onder `retired`.

## Tegenproef en besluit

De syntaxis van broncode bewijst geen inhoudelijke gelijkwaardigheid. Het bestand onder `config/` valt onder de bestaande verplichte REVIEW voor de exacte commit. Controleer per regel of de oude test de verwijderde route daadwerkelijk raakte, of het gedrag elders voortleeft en welke fout de regressietest ontdekt. Introduceer die fout tijdelijk in een geïsoleerde kopie en controleer dat de test faalt. Weiger een generieke of irrelevante vervanger. Bij gedeelde dekking moet de reviewer voor elk vervallen geval het verband kunnen aanwijzen. William geeft de GO na CI en review.

Deze wijziging faseert zelf geen tests uit. De regel geldt pas voor volgende PR’s zodra hij op main staat.
