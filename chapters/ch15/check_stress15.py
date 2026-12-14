"""Run only with the trusted project notebook."""
from pathlib import Path
import json
import sys

here = Path(__file__).parent
if str(here) not in sys.path:
    sys.path.insert(0, str(here))
env = {}
for c in json.loads((here / "stress15.ipynb").read_text())["cells"]:
    if c["cell_type"] == "code":
        exec("".join(c["source"]), env)
