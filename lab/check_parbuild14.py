"""Run only with the trusted project notebook."""
from pathlib import Path
import json

here = Path(__file__).parent
env = {}
for c in json.loads((here / 'parbuild14.ipynb').read_text())['cells']:
    if c['cell_type'] == 'code':
        exec(''.join(c['source']), env)
