from tests.browser_nox_annotate_fixture import app, texts
import json
from pathlib import Path
texts.extend(row[1] for row in json.loads(Path(__file__).with_name('plan.json').read_text())['cases'])
texts.append('Let op. Behalve bij jeuk.')
