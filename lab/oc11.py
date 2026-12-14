"""O11. USD integers. Trusted December 18 noon snapshots, separate from signed authority."""
import csv,json
from fractions import Fraction as F
from pathlib import Path
root=Path(__file__).parent/'o11'
M=10**6
inventory={'paid':('Loans','Principal'),'held':('Loans','Principal'),'before':('Other','Tile','Principal'),
           'after':('Other','Tile','Principal'),'loom':('Other','Loom','Principal'),'second':('Other','Twelve','Principal')}
def nat(*values):
    if any(type(x)!=int or x<0 for x in values):raise ValueError('whole nonnegative USD required')
def rows(case):
    with (root/'assets.csv').open() as f:return [r for r in csv.DictReader(f) if r['case']==case]
def value(p,amounts,rule):
    nat(p,*amounts.values())
    if rule not in ('A','B'):raise ValueError('unknown precedence')
    if any(v>p for v in amounts.values()):raise ValueError('above face')
    cuts={k:p-v for k,v in amounts.items()}
    if not cuts:return p,[]
    if rule=='A':
        largest=max(cuts.values())
        return p-largest,sorted(k for k,v in cuts.items() if v==largest)
    return max(0,p-sum(cuts.values())),sorted(cuts)
def total(case,rule,data=None):
    data=rows(case) if data is None else data
    if case not in inventory or sorted(r['line'] for r in data)!=sorted(inventory[case]):raise ValueError('inventory')
    trace={}
    for r in data:
        name=r['line']
        if r['case']!=case or r['kind']!=('cash' if name=='Principal' else 'loan'):raise ValueError('scope')
        p,b=int(r['face']),int(r['restricted'])
        nat(p,b)
        if b>p or (name!='Principal' and b):raise ValueError('restriction')
        flags=[] if r['flags']=='plain' else r['flags'].split('+')
        a={k:int(r[k]) for k in ('default','discount') if r[k]!=''}
        if sorted(flags)!=sorted(a) or (name=='Principal' and a):raise ValueError('category evidence')
        v,why=value(p,a,rule)
        trace[name]=dict(face=p,restricted=b,standalone=a,used=why,counted=v-b,cut=p-v+b)
    return sum(r['counted'] for r in trace.values()),trace
def tests(c,s,m):
    nat(c,s,m)
    out={}
    for k,active,d,t in [('S',s,s,120),('M',m,s+m,110)]:
        if not active:
            out[k]={'status':'retired'}
            continue
        gap=100*c-t*d
        out[k]=dict(covered=d,threshold_pct=t,ratio=str(F(c,d)),margin_cents=gap,status='pass' if gap>=0 else 'fail')
    return out
def failures(report):return [k for k,r in report.items() if r['status']=='fail']
def cure(c,s,m,pot,unit=1):
    nat(c,s,m,pot,unit)
    if not unit:raise ValueError('increment')
    need=0
    for row in tests(c,s,m).values():
        if row['status']=='fail':
            step=unit*row['threshold_pct']
            need=max(need,(-row['margin_cents']+step-1)//step)
    x=min(need,min(s,pot)//unit)*unit
    bad=failures(tests(c,s-x,m))
    return dict(payment=x,held=pot-x if bad else 0,equity=0 if bad else pot-x,remaining_failures=bad,
                previous=tests(c,s-x+unit,m) if x else None)
def flow(c,order='F11',interest=4600000,unit=1):
    nat(interest)
    if interest<1600000:raise ValueError('shortfall outside priority')
    if order not in ('F11','C11') or (order=='F11' and unit!=1):raise ValueError('instructions')
    s,m=80*M,10*M
    opening=tests(c,s,m)
    pot=interest-1600000
    if order=='F11':
        x=min(s,pot) if failures(opening) else 0
        decision=dict(payment=x,equity=pot-x,held=0)
    else:
        decision=cure(c,s,m,pot,unit)
        x=decision['payment']
    remaining=interest
    journal=[]
    for name,due in [('expenses',100000),('S interest',1200000),('M interest',300000),('S principal',x),('equity',decision['equity'])]:
        remaining-=due
        journal.append([name,due,remaining])
    assert remaining==decision['held']
    return dict(order=order,opening=opening,decision=decision,journal=journal,closing=tests(c,s-x,m),senior_after=s-x)
def run():
    out={}
    for case in inventory:
        for rule in (['A','B'] if case in ('loom','second') else ['A']):
            c,tr=total(case,rule)
            s=70*M if case=='second' else 80*M
            r=out[case+'-'+rule]=dict(c=c,trace=tr,report=tests(c,s,10*M))
            if case in ('before','after','loom'):r['full']=flow(c)
    for pot,unit in [(3000000,1),(3000000,100000),(1850000,100000)]:
        out[f'cure-{pot}-{unit}']=flow(97*M,'C11',1600000+pot,unit)
    return out
if __name__=='__main__':print(json.dumps(run(),indent=2))
