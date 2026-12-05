# #1288 · Linear-sync bij PR-gebeurtenissen

Sinds 3 december eindigt `GitHub Linear sync` bij elke PR-gebeurtenis in `startup_failure`. GitHub blokkeert `pull_request_target` standaard op publieke repo's.

De job `request-sync` reageert nu op `pull_request`, met dezelfde gebeurtenistypen, en alleen voor PR's waarvan de branch in deze repository staat. Forks krijgen geen schrijftoken en vragen dus geen sync aan; het uurschema dekt die. De job checkt niets uit en voert alleen `gh workflow run ... --ref main` uit. De bevoegde `reconcile`-job blijft ongewijzigd en draait alleen via schema of handmatige start op main.

`tests/test_linear_github_sync.py` legt de trigger, de beperking tot deze repository en het ontbreken van een checkout vast.
