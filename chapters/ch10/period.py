"""R10 v1. Conditional timing only. Trusted matching attestations, December 2026 UTC."""
from pathlib import Path
from datetime import datetime
import csv,json
from concentration import sheet
root=Path(__file__).parent/'r10'
M=1000000
END=111600
DAYS=(11,14,16,17,18,21)
def stamp(x):
    if type(x)!=int or not 110000<=x<=212359:raise ValueError('date range')
    return datetime(2026,12,x//10000,x//100%100,x%100)
def session(x,days=DAYS):
    stamp(x)
    return x//10000 in days and 900<=x%10000<=1600
def judge(row,cut=211100):
    stamp(cut)
    t,s=row['trade'],row['due']
    def out(path,result,reason):return [path,result,reason]
    if row['rule'] not in ('R10','T10'):raise ValueError('rule')
    if not session(t) or not session(s) or s<t:return out('calendar','fail','session or order')
    def seen(key):
        known=row['known']
        if key in ('posted','amount') and t<=END:known=row['posted']
        if known is None or stamp(known)>stamp(cut):return None
        return row[key]
    def decide(path,checks):
        bad=[key for key,val in checks if val is False]
        gap=[key for key,val in checks if val is None]
        return out(path,'fail' if bad else 'refer' if gap else 'pass',','.join(bad+['?'+k for k in gap]) or 'conditional')
    def test(key,fn):
        x=seen(key)
        return (key,None if x is None else bool(fn(x)))
    if row['rule']=='T10':
        return decide('trade',[('commitment',t<=END),('delivery',s<=181200)])
    if t<=END and s<=END:return out('ordinary','pass','conditional')
    if t<=END:
        after=[d for d in DAYS if d>END//10000][:2]
        return decide('carry',[('date',s//10000 in after),
          test('intake',lambda a:t<=a<=END and session(a)),
          test('posted',lambda a:t<=a<=END and session(a)),
          test('amount',lambda a:a==4*M),test('match',lambda a:a=='yes')])
    credit,verify=seen('credit'),seen('verify')
    return decide('fresh',[('window',t<=161400),('last',s<=171600),
      test('cause',lambda a:a=='early'),test('amount',lambda a:a>=4*M),
      test('credit',lambda a:session(a) and END<a<t),
      test('verify',lambda a:session(a) and END<a<t),
      ('credit order',None if None in (credit,verify) else credit<=verify),
      test('consent',lambda a:session(a) and END<a<t),
      ('consent order',None if None in (verify,seen('consent')) else verify<seen('consent')),
      test('match',lambda a:a=='yes')])
def draft(cash,reserved,disputed,senior):
    if any(type(x)!=int or x<0 for x in (cash,reserved,disputed,senior)):raise ValueError('whole nonnegative USD')
    free=cash-reserved-disputed
    if free<0:raise ValueError(f'uncovered {-free}')
    pay=min(free,senior)
    return dict(pay=pay,free_after=free-pay,cash_after=cash-pay,senior_after=senior-pay)
def packet():
    with (root/'tickets.csv').open() as f:
        rows=list(csv.DictReader(f))
    if len(set(r['id'] for r in rows))!=len(rows):raise ValueError('duplicate')
    for r in rows:
        for k in r:
            if k not in ('rule','id','cause','match'):r[k]=int(r[k]) if r[k] else None
        for k in ('match','cause'):r[k]=r[k] or None
        for k in ('trade','due','known','credit','verify','consent','intake','posted'):
            if r[k] is not None:stamp(r[k])
        if any(r[k] is not None and r['known'] is not None and r[k]>r['known'] for k in ('credit','verify','consent','intake','posted')):raise ValueError('future evidence')
    return {r['id']:r for r in rows}
def run():
    rows=packet()
    return dict(verdicts={k:judge(r) for k,r in rows.items()},early=judge(rows['P40'],111601),
     independent_opening_replays={k:sheet('Q9',['TP4'],sales)['groups']['G17'] for k,sales in [('P40',[]),('R44',['L20'])]},
     drafts={state:draft(c*M,r*M,0,80*M) for state,c,r in [('settled',6,0),('held',10,4),('released',10,0),('fresh',10,0),('decline_after_prepay',14,0)]})
if __name__=='__main__':print(json.dumps(run(),indent=2))
