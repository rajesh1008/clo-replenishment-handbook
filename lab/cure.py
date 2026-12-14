"""Full holder teaching branch. Integer cents, UTC seconds, no extra accrual."""
from datetime import datetime,timezone
def stamp(s):
    return datetime.strptime('2026-06-'+s,'%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
due=stamp('12 12:00:00')
deadline=stamp('17 12:00:00')
late=stamp('17 12:00:01')
monday=stamp('15 09:00:00')
def trace(events,asof,order='interest'):
    if order not in ('principal','interest') or asof<due: raise ValueError('outside scope')
    seen=set()
    outstanding={'principal':1000000000,'interest':5000000}
    cash=dict(principal=0,interest=0,recovery=0,unresolved=0)
    default=False
    applied=0
    log=[]
    for t,k,value in sorted(events):
        if t>asof: continue
        if t<due or type(value)!=int or value<=0 or k in seen: raise ValueError('invalid credit')
        seen.add(k)
        if t>deadline and sum(outstanding.values()): default=True
        if t>deadline and outstanding['interest']:
            raise ValueError('later interest needs allocation instruction')
        remain=value
        for part in [order,'principal' if order=='interest' else 'interest']:
            paid=min(remain,outstanding[part])
            outstanding[part]-=paid
            remain-=paid
            cash['recovery' if t>deadline else part]+=paid
        cash['unresolved']+=remain
        applied+=value
        if applied!=sum(cash.values()) or 1005000000!=sum(outstanding.values())+applied-cash['unresolved']:
            raise ValueError('conservation')
        log.append(dict(id=k,utc=t.isoformat(),cash=cash.copy(),outstanding=outstanding.copy()))
    if asof>deadline and sum(outstanding.values()): default=True
    return dict(as_of=asof.isoformat(),allocation=order,default_occurred=default,open_claim=outstanding,cash=cash,events=log)
initial=[(monday,'K1',205000000),(deadline,'K2',799999999)]
def scenarios():
    return {k:trace(initial+extra,late) for k,extra in [('no_cent',[]),('timely',[(deadline,'K3',1)]),('late',[(late,'K3',1)])]}
