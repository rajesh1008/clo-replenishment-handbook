"""North Quay S1. Fixed one-lot replay from a trusted, synthetic USD file."""
import csv,json
from datetime import datetime,date,timedelta
from pathlib import Path
from fractions import Fraction as F

def natural(*values):
    if any(type(v)!=int or v<0 for v in values):raise ValueError('non-negative integer required')

def price(face=2000000,quote=9750,days=30):
    natural(face,quote,days)
    if not face or days>90:raise ValueError('outside coupon')
    clean=F(face*quote,10000)
    bought=F(face*9*days,36000)
    return clean,bought,clean+bought

def can_bind(credit,checked,deadline=50400,ready=0,principal=40000):
    # seconds since midnight on 30 September, officer needs 30 s
    natural(deadline,ready,principal)
    if principal>40000 or deadline>86400:raise ValueError('scope')
    if credit is None or checked is None:return False
    natural(credit,checked)
    if checked<credit:raise ValueError('premature verification')
    return max(checked,ready)+30<deadline and 1950000+principal>=price()[2]

def paydown(day):
    elapsed=(date.fromisoformat(day)-date(2026,9,5)).days
    if not 0<=elapsed<30:raise ValueError('outside pre-delivery range')
    clean,accrued,wire=price(1800000)
    seller=price(200000,9750,elapsed)[1]
    return dict(clean=clean,accrued=accrued,wire=wire,retired_interest=seller,
                total_coupon=seller+price(1800000,9750,90)[1],available=1990000-wire,
                measure=94960000+1800000+2040000-wire+accrued)

def recover(unrecovered,received,same=True):
    natural(unrecovered,received)
    if type(same)!=bool:raise ValueError('coupon identity required')
    restoration=min(unrecovered,received) if same else 0
    return restoration,received-restoration,unrecovered-restoration

def source():
    with Path(__file__).with_name('kiln.csv').open(newline='') as f:return list(csv.DictReader(f))

rules={'agent':('M40',40000),'credit':('B40',40000),'verify':('V40',40000),
       'bind':('NQ42',1965000),'debit':('P42',1965000),'delivery':('A42',2000000),
       'coupon':('K90',45000)}
def replay(rows,cut='2026-12-31T23:59:59'):
    cutoff=datetime.fromisoformat(cut)
    seen={};confirmed={};messages={};trace=[];done=set()
    bank=2000000;loan=40000;transit=reserve=pending=kiln=paid=bought=income=0
    for r in sorted(rows,key=lambda r:(datetime.fromisoformat(r['known']),r['message'])):
        received=datetime.fromisoformat(r['known'])
        if received>cutoff:break
        m,k,event=r['message'],r['kind'],r['movement']
        effective=datetime.fromisoformat(r['effective'])
        if effective>received:raise ValueError('future fact')
        if not r['usd'].isascii() or not r['usd'].isdecimal():raise ValueError('invalid USD')
        n=int(r['usd'])
        body=(event,k,effective,n)
        if not m or messages.setdefault(m,(body,received))!=(body,received):raise ValueError('message conflict')
        if event in seen:
            if seen[event]!=body:raise ValueError('movement conflict')
            trace.append(dict(trace[-1],known=r['known'],message=m,event='repeat '+event))
            continue
        if rules.get(k)!=(event,n):raise ValueError('unmatched instruction')
        # The fictional mandate requires a confirmed sequence through payment.
        # Delivery is different. Its effective time can precede notice of debit.
        predecessor={'credit':'agent','verify':'credit','bind':'verify','debit':'bind','coupon':'delivery'}
        if k in predecessor:
            previous=predecessor[k]
            lag=timedelta(seconds=30 if k=='bind' else 0)
            if previous not in confirmed or effective<confirmed[previous]+lag:
                raise ValueError('premature '+k)
        if k in ('delivery','debit') and effective.date()!=date(2026,10,5):
            raise ValueError('changed settlement terms')
        if k=='coupon' and effective.date()!=date(2026,12,4):
            raise ValueError('changed coupon terms')
        confirmed[k]=received
        seen[event]=body
        if k=='agent':loan-=n;transit+=n
        elif k=='credit':
            if 'agent' not in done:raise ValueError('missing agent')
            transit-=n;bank+=n;pending+=n
        elif k=='verify':
            if 'credit' not in done:raise ValueError('missing bank')
            pending-=n
        elif k=='bind':
            if 'verify' not in done or not '2026-10-01T09:10:30'<=r['effective']<'2026-10-01T10:00:00':
                raise ValueError('commitment gate')
            reserve=n
        elif k=='debit':
            if 'bind' not in done:raise ValueError('unexpected payment')
            bank-=n;reserve-=n;paid+=n
        elif k=='delivery':
            if 'debit' not in done:raise ValueError('check payment first')
            if not seen['P42'][2]<=effective:raise ValueError('wrong transfer order')
            kiln=n;paid=0;bought=15000
        elif k=='coupon':
            if 'delivery' not in done:raise ValueError('entitlement missing')
            principal,income,bought=recover(bought,n)
            bank+=principal
        done.add(k)
        free=bank-50000-pending-reserve
        if min(free,bank,loan,transit,paid,reserve,pending)<0:raise ValueError('balance')
        trace.append(dict(message=m,known=r['known'],event=event,mill=loan,agent=transit,
            principal=bank,unverified=pending,reserve=reserve,open_payment=paid,kiln=kiln,
            bought=bought,interest=income,free=free,hold=bool(paid)))
    return trace

def experiment():
    failures={}
    for name,change in [('mismatch',{'usd':'1964999'}),('second_debit',{'movement':'P43'})]:
        rows=source();rows[6].update(change)
        try:replay(rows)
        except ValueError as e:failures[name]=str(e)
    return dict(ledger=replay(source()),exceptions=failures,original=price(),
        revised=paydown('2026-10-02'),timing=[can_bind(50200,t) for t in [50369,50370,50371]])

def split(principal,interest,quote=9750,days=30):
    natural(principal,interest)
    clean,earned,_=price(100000,quote,days)
    feasible=[n for n in range(21) if clean*n<=principal and earned*n<=interest]
    n=max(feasible)
    return n,principal-n*clean,interest-n*earned

def delay(days,credit):
    natural(days)
    if type(credit)!=bool:raise ValueError('credit terms')
    clean,gross,_=price(days=30+days)
    bought=gross-(500*days if credit else 0)
    return clean+bought,45000-bought,F(1965000*days,10000)

if __name__=='__main__':print(json.dumps(experiment(),default=str,indent=2))
