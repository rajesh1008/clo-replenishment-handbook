"""Synthetic I12. Whole USD inputs, exact cents on supplied paths only."""
import csv,json
from datetime import datetime
from pathlib import Path
CUT=(202609181200,202612181200,202703181200)
NAMES={'pool','mix','other','late','fresh'}
def read():
    with (Path(__file__).parent/'i12/credits.csv').open() as f:
        return [{k:v if k=='ref' else int(v) for k,v in r.items()} for r in csv.DictReader(f)]
def nat(*xs):
    if any(type(x)!=int or x<0 for x in xs):raise ValueError('whole dollars or times')
def collect(rows,k):
    if k not in (1,2):raise ValueError('cut')
    if len(rows)!=5 or {r['ref'] for r in rows}!=NAMES:raise ValueError('inventory')
    g=p=0
    refs=[]
    for r in rows:
        c=r['credit']
        nat(c)
        datetime.strptime(str(c),'%Y%m%d%H%M')
        if not CUT[0]<c<=CUT[-1]:raise ValueError('window')
        if not CUT[k-1]<c<=CUT[k]:continue
        a=r['known']
        nat(a)
        datetime.strptime(str(a),'%Y%m%d%H%M')
        if not c<=a<=CUT[k]:raise ValueError('allocation pending')
        i,b,t=r['interest'],r['principal'],r['total']
        nat(i,b,t)
        if i+b!=t:raise ValueError('split')
        refs.append(r['ref'])
        g+=i
        p+=b
    return dict(refs=sorted(refs),gross=g,principal=p)
def distribute(gross,senior=80000000,mezz=10000000,waiver=10000):
    nat(gross,senior,mezz,waiver)
    if not senior or not mezz or waiver>50000:raise ValueError('terms')
    if senior%200 or mezz%100:raise ValueError('whole coupon domain')
    s=senior*3//200
    m=mezz*3//100
    management=50000-waiver
    net=gross-60000-management
    margins=[100*net-120*s,100*net-110*(s+m)]
    cash=gross
    paid={}
    unpaid={}
    for name,bill in [('admin',60000),('manager',management),('S',s),('M',m)]:
        paid[name]=min(cash,bill)
        cash-=paid[name]
        unpaid[name]=bill-paid[name]
    principal=equity=0
    state='short'
    if not any(unpaid.values()):
        if min(margins)>=0:state, equity='release',cash
        else:state, principal='divert',min(cash,senior)
    held=cash-equity-principal
    if held:state='refer excess'
    return dict(net=net,due=[s,m],margin_cents=margins,paid=paid,unpaid=unpaid,
                state=state,retired=principal,equity=equity,held=held,closing=senior-principal)
def run(rows=None):
    if rows is None:rows=read()
    out=[]
    senior=80000000
    for k in (1,2):
        a=collect(rows,k)
        d=distribute(a['gross'],senior)
        out.append(dict(cut=CUT[k],**a,**d))
        if d['state'] in ('short','refer excess'):break
        senior=d['closing']
    return out
if __name__=='__main__':print(json.dumps(run(),indent=2))
