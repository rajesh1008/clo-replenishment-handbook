"""Orchard Eleven. Whole USD, authoritative whole price points. Synthetic instructions."""
import json
from oc11 import M,nat,tests,flow
def orchard(price,allowance=8*M,discount=70,order=('E1','E2','E3')):
    nat(price,allowance,discount)
    if max(price,discount)>100 or sorted(order)!=['E1','E2','E3']:raise ValueError('scope')
    data={'E1':(5*M,price,discount),'E2':(6*M,75,100),'E3':(4*M,90,100)}
    remaining=max(0,sum(r[0] for r in data.values())-allowance)
    lines={}
    for k in sorted(order,key=lambda k:(data[k][1],k)):
        p,bid,limit=data[k]
        used=min(remaining,p)
        cents=used*min(bid,limit)+(p-used)*limit
        if cents%100:raise ValueError('sub-dollar contribution outside worksheet')
        lines[k]={'assigned':used,'counted':cents//100}
        remaining-=used
    c=86*M+sum(v['counted'] for v in lines.values())
    return dict(total=c,lines=lines,report=tests(c,80*M,10*M))
def observation(cut,history):
    if cut not in (1200,1210) or history not in ('new','correction','conflict'):raise ValueError('cut or history')
    observations=[('V1',1145,1147,75,None),('V2' if history=='new' else 'V3',1203 if history=='new' else 1145,1204,80,'V1' if history=='correction' else None)]
    visible=[r for r in observations if r[1]<=1200 and r[2]<=cut]
    active=[r for r in visible if r[0] not in {v[4] for v in visible}]
    if len(active)!=1:return dict(status='refer',refs=[r[0] for r in active])
    key,_,_,price,_=active[0]
    report=orchard(price)
    return dict(status='calculated',ref=key,report=report,distribution=flow(report['total']))
if __name__=='__main__':
    print(json.dumps({f'{k}-{t}':observation(t,k) for t in (1200,1210) for k in ('new','correction','conflict')},indent=2))
