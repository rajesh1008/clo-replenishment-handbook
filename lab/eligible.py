"""E8. Fixed synthetic inventory and approved sources, read-only. No orders."""
from pathlib import Path
from datetime import datetime,date
from itertools import product
import csv,sqlite3,json
root=Path(__file__).with_name('e8')
owners=dict(rank='credit',country='registry',currency='terms',maturity='terms',grade='Compass-C1')
vocab={'rank':({'FIRST'},{'SECOND','SUBORDINATE'}),'country':({'US','CA'},{'GB','DE'}),
       'currency':({'USD_ONLY'},{'CHOICE','OTHER'}),'grade':({'A','B'},{'C','D'})}
def read(name):
    with (root/(name+'.csv')).open() as f:return list(csv.DictReader(f))
def stamp(t):
    if type(t)!=str or len(t)!=16 or datetime.fromisoformat(t).isoformat(timespec='minutes')!=t:
        raise ValueError('UTC minute')
    return t
def find_state(k,v):
    if k=='maturity':
        try:
            d=date.fromisoformat(v)
            if d.isoformat()!=v:return 'refer'
        except (TypeError,ValueError):return 'refer'
        return 'pass' if date(2026,12,4)<d<=date(2031,6,30) else 'fail'
    good,bad=vocab[k]
    return 'pass' if v in good else 'fail' if v in bad else 'refer'
def combine(states):
    if len(states)!=5 or not set(states)<={'pass','fail','refer'}:raise ValueError('states')
    if 'fail' in states:return 'fail'
    return 'refer' if 'refer' in states else 'pass'
def run(rows=None,event='2026-12-04T10:00',cut='2026-12-04T10:00',offers=None):
    if not '2026-12-04T09:20'<=stamp(event)<'2026-12-04T11:00' or stamp(cut)<event:
        raise ValueError('outside E8 teaching window')
    original=read('offers')
    if offers is None:offers=original
    if rows is None:rows=read('observations')
    db=sqlite3.connect(':memory:')
    try:
        db.execute('pragma foreign_keys=on')
        db.executescript((root/'schema.sql').read_text())
        db.executemany('insert into policy values (?,?)',owners.items())
        def insert(table,r):
            cols=[f[1] for f in db.execute('pragma table_info('+table+')')]
            if set(cols)!=set(r) or not all(type(v)==str and v.strip() for v in r.values()):raise ValueError('schema')
            db.execute('insert into '+table+' values ('+','.join('?' for _ in cols)+')',[r[k] for k in cols])
        if sorted(offers,key=lambda r:r['facility'])!=sorted(original,key=lambda r:r['facility']):raise ValueError('offer inventory')
        for r in offers:insert('offer',r)
        seen={}
        repeats=[]
        for r in rows:
            if stamp(r['known'])>cut:continue
            stamp(r['start'])
            stamp(r['stop'])
            ref=r['ref']
            if ref in seen:
                if seen[ref]!=r:raise ValueError('conflicting identity '+ref)
                repeats.append(ref)
                continue
            insert('obs',r)
            seen[ref]=r
        pool={r['facility']:{k:[] for k in owners} for r in offers}
        used=set()
        for i,k,ref,v in db.execute((root/'lookup.sql').read_text(),dict(event=event,cut=cut)):
            if ref:
                pool[i][k].append((ref,v))
                used.add(ref)
        results={}
        for i,sector,usd in db.execute('select facility,sector,usd from offer order by facility'):
            states={}
            for k,hits in pool[i].items():
                state=find_state(k,hits[0][1]) if len(hits)==1 else 'refer'
                why='missing' if not hits else 'multiple' if len(hits)>1 else hits[0][1]
                states[k]=dict(state=state,reason=why,refs=[h[0] for h in hits])
            status=combine([a['state'] for a in states.values()])
            health=20000000+(usd if sector=='health' else 0)
            left=10000000-usd
            results[i]=dict(fields=states,status=status,health=health,remaining=left,
                            survives=status=='pass' and health<=25000000 and left>=0)
        return dict(deal='NQ1',schedule='E8',event=event,cut=cut,results=results,
                    excluded=sorted(set(seen)-used),repeats=sorted(repeats))
    except (KeyError,sqlite3.IntegrityError) as e:raise ValueError('invalid packet') from e
    finally:db.close()
def oracle(states):
    choices={'pass':[True],'fail':[False],'refer':[True,False]}
    answers={all(x) for x in product(*(choices[s] for s in states))}
    return {True:'pass',False:'fail'}[answers.pop()] if len(answers)==1 else 'refer'
def late(grade='B'):
    obs=read('observations')
    old=next(r for r in obs if r['ref']=='BD2G')
    old['stop']='2026-12-04T10:00'
    return obs+[dict(old,ref='G2',value=grade,start=old['stop'],stop='2026-12-05T00:00',known='2026-12-04T10:07')]
if __name__=='__main__':print(json.dumps(run(),indent=2))
