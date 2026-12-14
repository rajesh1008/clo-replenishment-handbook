"""Approved Q13 snapshots only. Integer millions, basis points, recovery percent."""
import csv,json
from pathlib import Path
from datetime import date
from fractions import Fraction as F
BASE=date(2027,3,22)
GRID={'Flint':100,'Clay':400,'Silt':900}
def load():
    def table(name):
        with (Path(__file__).parent/'q13'/name).open() as f:return list(csv.DictReader(f))
    return table('loans.csv'),table('dues.csv')
def number(x):
    if not isinstance(x,str) or not x.isascii() or not x.isdigit():raise ValueError('unit or missing')
    return int(x)
def assess(data,choice='hold',ref=200):
    loans,dues=data
    if type(ref)!=int or ref<0 or choice not in ('hold','H','L'):raise ValueError('terms')
    if len(loans)!=5 or {x['id'] for x in loans}!=set('ABCHL'):raise ValueError('inventory')
    if any(x['id'] not in set('ABCHL') for x in dues):raise ValueError('orphan')
    floating=live=spread=years=points=recovery=workout=0
    detail={}
    for x in loans:
        key=x['id']
        if key in ('H','L') and key!=choice:continue
        face=number(x['face'])
        if not face or key in ('H','L') and face!=10:raise ValueError('size')
        if x['status']=='default' and key in 'ABC':
            workout+=face
            continue
        if x['status']!='live' or x['grade'] not in GRID:raise ValueError('status or grade')
        rate=number(x['recovery'])
        if rate>100:raise ValueError('recovery')
        payments={}
        for row in dues:
            if row['id']!=key:continue
            d=date.fromisoformat(row['date'])
            if d<=BASE or (d.month,d.day)!=(3,22) or d in payments:raise ValueError('date or duplicate')
            amount=number(row['amount'])
            if not amount:raise ValueError('instalment')
            payments[d]=amount
        if sum(payments.values())!=face:raise ValueError('incomplete')
        life=sum((d.year-BASE.year)*v for d,v in payments.items())
        contribution=0
        if x['kind']=='float':
            contribution=face*(number(x['margin'])+max(0,number(x['floor'])-ref))
            floating+=face
        elif x['kind']!='fixed' or x['margin'] or x['floor']:raise ValueError('kind')
        grade=face*GRID[x['grade']]
        detail[key]=[contribution,life,grade,face*rate]
        live+=face
        spread+=contribution
        years+=life
        points+=grade
        recovery+=face*rate
    cash=10 if choice=='hold' else 0
    if cash+live+workout!=100 or not floating:raise ValueError('population')
    mass=[spread,years,points,recovery]
    slack=[spread-380*floating,3*live-years,270*live-points,recovery-50*live]
    return dict(choice=choice,ref=ref,cash=cash,workout=workout,detail=detail,weights=[floating,live],
        mass=mass,averages=[str(F(v,w)) for v,w in zip(mass,[floating,live,live,live])],
        slack=slack,rejection=[k for k,v in zip(['spread','life','grade','recovery'],slack) if v<0])
if __name__=='__main__':print(json.dumps([assess(load(),c) for c in ('hold','H','L')],indent=2))
