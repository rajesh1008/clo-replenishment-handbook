"""Exact client entitlements and treasury bridge. USD thousands."""
from fractions import Fraction as F
from distribution import check
import json

def custody(assigned,old_payment=250,new_payment=400):
    check(assigned,old_payment,new_payment)
    if assigned>50 or old_payment>250 or new_payment>400 or (old_payment<250 and new_payment):
        raise ValueError('unsupported assignment or priority')
    out={}
    for name,old,new in [('Amber',150-assigned,160),('Flint',100,160),('Moss',assigned,80)]:
        a=F(old_payment*old,250)
        b=F(new_payment*new,400)
        out[name]=dict(old_paid=a,new_paid=b,total=a+b,old_due=old-a,new_due=new-b)
    return out

def funding(rule,state,price=1900):
    check(price)
    if rule not in ('R','T') or state not in ('waiting','paid','cancelled','delayed'):
        raise ValueError('unresolved')
    bank=(2000 if rule=='R' else 1750)-(120 if state=='paid' else 0)
    reserved=120 if state in ('waiting','delayed') else 0
    free=bank-reserved-50
    return dict(bank=bank,protected=reserved,available=free,margin=free-price)

def bridge(snapshot,includes,receipt):
    check(snapshot)
    if type(includes) is not bool or receipt!=('P120','NQ1',120,'final'):
        raise ValueError('unconfirmed evidence')
    return snapshot-(0 if includes else 120)-50

if __name__=='__main__':
    print(json.dumps(dict(assignments={n:custody(n) for n in (0,30,50)},partial=custody(30,180,0),
        funding={r:{s:funding(r,s) for s in ['waiting','paid','cancelled','delayed']} for r in 'RT'}),
        default=str,indent=2))
