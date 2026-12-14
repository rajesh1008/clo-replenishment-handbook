"""Fixture author only. Creates simulated review records. Never use to clear a hold."""
import hashlib,json
from pathlib import Path
p=Path(__file__).parent
def digest(b):return hashlib.sha256(b).hexdigest()
def put(f,obj):
 b=(json.dumps(obj,indent=2)+'\n').encode()
 (p/f).write_bytes(b)
 return digest(b)
source={s:dict(deal=deal,role=role,sha=digest((p/s).read_bytes())) for s,deal,role in zip('BSFRN',['SR7','SR7','SR8','SR7','SR7'],['base','change','base','report','note'])}
put('inventory.json',source)
for chain in ['B','BS']:
 graph={'screen':['T','A','H','route'],'route':['X','M'],'T':['event'],'A':['written'],'H':['suspended'],'X':['T','launch'],'M':['D'],'D':['face']}
 spans={k:['B',i] for i,k in enumerate('TAHMXD',1)}
 if chain=='BS':
  spans.update(S=['S',1],D=['S',2],prior=['B',6])
  graph.update(D=['S','face','clean'],S=['prior','T'],prior=[])
 rules=dict(deal='SR7',chain=chain,graph=graph,spans=spans,files={s:source[s]['sha'] for s in chain},method='outstanding' if chain=='B' else 'lower_clean',minimum_usd=4000000,scope='M',rejected='total settlement including fees',calendar='UTC minute 2026 Nov 1 inclusive to Dec 10 exclusive, X until Nov 5 exclusive, S from Dec 1 inclusive')
 sha=put(chain+'.json',rules)
 put(chain+'.review',dict(role='terms officer',decision='approved',chain=chain,sha=sha,at='2026-10-30T12:00' if chain=='B' else '2026-12-01T09:40'))
