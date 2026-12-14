"""Chapter 2 • pool and holder reconstruction. Exact fractional calculations."""
import json
from pathlib import Path
from fractions import Fraction as F
from decimal import Decimal, ROUND_HALF_UP
from itertools import accumulate
from stack import collect
M=10**6

def capital(resources, senior, middle, final):
    if min(resources,senior,middle,final)<0 or final>resources:
        raise ValueError('outside the terminal loss exercise')
    senior_paid=min(senior,final)
    middle_paid=min(final-senior_paid,middle)
    return dict(headroom=resources-senior,senior_short=senior-senior_paid,
                middle_short=middle-middle_paid,residual=final-senior_paid-middle_paid)

def custody(positions,payment,expected):
    if not positions or any(p<0 for p in positions.values()) or sum(positions.values())!=expected:
        raise ValueError('position break')
    if expected<=0 or not 0<=payment<=expected:raise ValueError('class payment')
    return {name:F(q*payment,expected) for name,q in positions.items()}

def fen(included,opening,events):
    # Key = source, facility, event. Amounts in USD. No netting on the remittance.
    seen=dict(included)
    pending=sum(p+i for p,i in seen.values())
    for key,p,i in events:
        if key[:2]!=('Slate','FG6') or min(p,i)<0:raise ValueError('wrong facility or sign')
        if key in seen:
            if seen[key]!=(p,i):raise ValueError('conflicting event')
            continue
        seen[key]=(p,i)
        opening-=p
        pending+=p+i
    if opening<0:raise ValueError('negative loan')
    return opening,pending

def bill(p):
    return (Decimal(p)*Decimal('0.06')*10/360).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)

def accounts():
    # USD thousands. Transit is a separate confirmed claim.
    ledger=[('open',150,20,0,0),('in',800,32,0,0),('P19 debit',-300,0,0,300),
            ('P19 credit',0,0,300,-300),('interest',0,-40,40,0),('out',0,0,-340,0)]
    snapshots=list(zip(*(list(accumulate(c)) for c in zip(*(r[1:] for r in ledger)))))
    if any(min(row)<0 for row in snapshots):raise ValueError('overdrawn')
    return dict(zip([r[0] for r in ledger],snapshots))

def sterling(q,rate,unit):
    rate=F(rate)
    if rate<=0 or unit not in ('GBP/USD','USD/GBP'):raise ValueError('quote')
    return q*F(rate) if unit=='GBP/USD' else F(q)/F(rate)

def harbour(other):
    if not 0<=other<=94:raise ValueError('other loss')
    def lender(x):
        m=capital(100,80,10,100-x)['middle_short']
        return F(m,5)
    before=lender(other)
    after=4+lender(other+6)
    return before,after,after-before

def bell_input():
    return json.loads(Path(__file__).with_name('bell.json').read_text())

def bell(packet):
    debt=packet['debt']
    order=packet['priority']
    pay=packet['repaid']
    if set(debt)!=set(order) or len(order)!=len(debt) or set(pay)-set(debt):
        raise ValueError('priority or payment identity')
    if any(not 0<=pay.get(k,0)<=debt[k] for k in debt):raise ValueError('principal overpayment')
    outstanding={k:debt[k]-pay.get(k,0) for k in order}
    cash=F(packet['performing'])+F(packet['recovery'])
    if cash!=F(packet['summary']):raise ValueError('summary differs')
    if min(F(packet['performing']),F(packet['recovery']),packet['residual'])<0:raise ValueError('negative')
    name,kind,face=packet['investor']
    if not 0<face<=debt[kind]:raise ValueError('holder')
    fraction=F(face,debt[kind])
    allocations={}
    for k in order:
        allocations[k]=min(cash,outstanding[k])
        cash-=allocations[k]
    received=fraction*(allocations[kind]+pay.get(kind,0))
    return dict(investor=name,paid=received,loss=face-received,distributed=allocations,
                available_before_loss=sum(outstanding.values())+packet['residual'],residual=cash)

def study():
    reg={'Pine':32,'Rowan':20,'Ash':16,'Elmbridge':12}
    out=bell(bell_input())
    return dict(post_repayment=capital(90,70,10,67),custody=custody(reg,10,80),
                accounts_k=accounts(),harbour={x:harbour(x) for x in [0,8,10,16,20]},bell=out)
if __name__=='__main__':print(json.dumps(study(),default=str,indent=2))
