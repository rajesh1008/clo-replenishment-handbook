"""Private teaching schedules only. All amounts in integer USD thousands."""
from datetime import datetime
from itertools import product
import json

def check(*numbers):
    if any(type(n) is not int or n<0 for n in numbers):
        raise ValueError('non-negative integer USD thousands required')

def current(i,p,authority):
    """30 September only. Signed pass and no old claims."""
    check(i,p)
    if authority not in ('R','T') or i<1700:raise ValueError('refer')
    ordinary=min(400,i-1700)
    extra=min(400-ordinary,250,p) if authority=='T' else 0
    senior=min(3000,p-extra)
    return dict(ordinary=ordinary,extra=extra,unpaid=400-ordinary-extra,
                equity=i-1700-ordinary,principal=senior,cash=p-extra-senior,debt=80000-senior)

def second(rule,i,old_first=True):
    check(i)
    first=current(1850,5000,rule)
    if i<1640:raise ValueError('senior shortfall')
    available=i-1640
    claims=[first['unpaid'],400]
    paid=[0,0]
    for j in ([0,1] if old_first else [1,0]):
        paid[j]=min(available,claims[j])
        available-=paid[j]
        claims[j]-=paid[j]
    principal=min(3000,first['cash'])
    return dict(paid=paid,unpaid=claims,equity=available,debt=first['debt']-principal,
                external=1640+sum(paid)+principal+available)

def expenses(i,status,rule='E'):
    check(i)
    if status not in ('pass','fail') or rule not in ('E','E2') or not 2100<=i<=82100:
        raise ValueError('outside expense card')
    rest=i-2100
    senior=rest if status=='fail' else 0
    later=min(40,rest-senior) if rule=='E' else 0
    return [100+later,40-later,senior,rest-senior-later]

def route(assets,free,rule,debt=90000):
    """W4 only. 80,000 senior, positive combined debt, no maturity event."""
    check(assets,free,debt)
    if debt<80000 or rule not in ('Sweep','Restore'):raise ValueError('scope')
    deficit=max(0,11*debt-10*assets)
    required=(deficit+10)//11
    paid=min(80000,free,free if rule=='Sweep' and deficit else required)
    passes=11*(debt-paid)<=10*assets
    if debt==paid:raise ValueError('closed class')
    equity=free-paid if (not deficit or (rule=='Restore' and passes)) else 0
    return dict(senior=paid,equity=equity,held=free-paid-equity,met=passes,remaining=debt-paid)

def solve(a=1600,b=400,p=250,interest=1750,observed=None):
    """Return (principal to senior coupon, principal to mezzanine coupon)."""
    check(a,b,p,interest)
    if observed is not None:check(observed)
    for x in range(min(p,a)+1):
        y=p-x
        if y>b:continue
        if (a-x)+(b-y)!=interest:continue
        if observed is not None and b-y!=observed:continue
        yield x,y

MEASURE='2026-09-28T17:00:00'
records=[(7,MEASURE,'08:42:00',6000),(1,'2026-09-30T00:00:00','08:53:00',9000),
         (8,MEASURE,'09:07:00',8000),(7,MEASURE,'09:12:00',6000)]
def assessment(events,cut):
    # Acceptance timestamps are all on 29 September UTC. Input limited to one source and deal.
    def stamp(t):return datetime.fromisoformat('2026-09-29T'+t)
    known={}
    for rev,at,accepted,deduction in events:
        if at!=MEASURE or stamp(accepted)>stamp(cut):continue
        check(rev,deduction)
        if known.setdefault(rev,deduction)!=deduction:raise ValueError('conflicting revision')
    if not known:raise ValueError('missing assessment')
    rev=max(known)
    return rev,route(105000-known[rev],2500,'Restore')

def experiment():
    timeline={}
    for cut in ('09:00:00','09:07:00','09:15:00'):
        timeline[cut]=assessment(records,cut)
    try:assessment(records+[(8,MEASURE,'09:12:00',7000)],'09:15:00')
    except ValueError as reason:timeline['disputed']=str(reason)
    return dict(september={r:current(1850,5000,r) for r in 'RT'},
        december={r:second(r,2400) for r in 'RT'},old_first=second('R',1820),
        new_first=second('R',1820,False),
        expenses=[expenses(2125,'pass'),expenses(2125,'fail'),expenses(2180,'pass'),expenses(2180,'pass','E2')],
        test={str(a):[route(a,2500,r) for r in ('Sweep','Restore')] for a in [105000,97000]},
        timeline=timeline,counts=[len(list(solve(observed=o))) for o in [None,150,240,100]],
        changed=list(solve(1540,480,360,1660,300)))
if __name__=='__main__':print(json.dumps(experiment(),indent=2))
