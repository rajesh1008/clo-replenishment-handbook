"""Rebuild the forensic records and execute the plain Python notebook cells."""
import json,sys
from pathlib import Path
from repair import base,at,check,steps,transfer,credit,SQL
from cure import scenarios,initial,trace,monday,deadline
root=Path(__file__).resolve().parents[1]
db=base()
cases={str(t):check(db,t) for t in [at(10,15),at(10,42),at(10,46)]}
cases['restated']=check(db,at(10,42),at(10,46))
credit(db,'D42')
try:
    check(db,at(10,47),sql=SQL.replace('LEFT JOIN','JOIN'))
except ValueError as e:
    assert str(e)=='credit population changed'
    cases['injected_fault']=str(e)
else: raise AssertionError('missing credit was silently dropped')
result=dict(receipts=cases,cure=scenarios(),repair=dict(steps()),transfer=transfer(),
    allocations=[trace(initial,t,o) for t in (monday,deadline) for o in ('principal','interest')])
(root/'evidence/events.json').write_text(json.dumps(result,indent=2))
env={}
for c in json.loads((root/'lab/receipts.ipynb').read_text())['cells']:
    if c['cell_type']=='code':exec(''.join(c['source']),env)
print('Plain Python notebook cells completed.')
