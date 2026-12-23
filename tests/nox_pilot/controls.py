from pathlib import Path
import json
import sys
import xml.etree.ElementTree as ET
root=ET.parse(sys.argv[1])
rows=[]
for case in root.iter('testcase'):
    if any(case.find(name) is not None for name in ['failure','skipped','error']):
        raise SystemExit('Onvolledig bewijs: '+case.get('name'))
    rows.append(case.get('classname')+'::'+case.get('name'))
assert rows
Path(__file__).with_name('controls.json').write_text(json.dumps(rows,indent=2)+'\n')
