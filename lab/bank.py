"""K42 perspective matrix B1. USD thousands, recovery in integer percent."""
from pathlib import Path
import csv,json
from datetime import datetime
from fractions import Fraction as F
from settle import price

def valid(*xs):
    if any(type(x)!=int or x<0 for x in xs):raise ValueError('unsigned integers only')

def pay(resources):
    senior=min(77000,resources)
    middle=min(resources-senior,10000)
    return [senior,middle,resources-senior-middle]

def matrix(seller,cover,other,recovery):
    valid(other,recovery)
    if other>94960 or recovery>100:raise ValueError('outside stress')
    if seller not in ('Larch','Slate') or cover not in ('none','band','full'):
        raise ValueError('unresolved party or terms')
    if seller=='Slate' and cover!='none':raise ValueError('unsupported letter')
    clean,bought,wire=(int(x/1000) for x in price())
    sold=2000 if seller=='Larch' else 0
    face=3000-sold
    missing=20*(100-recovery)
    support={'none':0,'band':min(600,max(0,missing-100)),'full':missing}[cover]
    before=pay(94960-other+2040)
    after=pay(94960-other+2040-wire+bought+2000-missing+support)
    old=30*recovery+F(before[1],5)
    new=face*recovery//100+(clean if sold else 0)-support+F(after[1],5)
    return dict(direct=face,bank_wire=wire if sold else 0,vehicle_gain=2000-clean,
                payment=support,keep_queue=before,buy_queue=after,
                note_change=F(after[1]-before[1],5),keep=old,buy=new,advantage=new-old)

def bridge(timely,qualified,later):
    valid(timely,later)
    if type(qualified)!=bool or timely+later>900:raise ValueError('bad evidence')
    gap=max(0,600-timely)
    draw=gap if qualified else 0
    repaid=min(draw,later)
    return dict(draw=draw,unfunded=gap-draw,repaid=repaid,loss=draw-repaid,left=later-repaid)

def group(opening=80,closing=75,convert=False):
    valid(opening,closing)
    if not opening or not closing or type(convert)!=bool:raise ValueError('pence per dollar')
    a=F(opening,100)
    b=F(closing,100)
    old=3400*a
    new=1950*(a if convert else b)+1570*b
    return dict(old=old,new=new,delta=new-old,fx=3400*(b-a),principal=120*b,early=1950*(a-b) if convert else 0)

def source():
    with Path(__file__).with_name('bank.csv').open(newline='') as f:return list(csv.DictReader(f))

def load(rows,cut='2026-10-05T12:00:00'):
    out={}
    for r in rows:
        if set(r)!=set('case seller cover other recovery unit known'.split()) or not all(r.values()):
            raise ValueError('missing field')
        if r['case'] in out or r['unit']!='USD000':raise ValueError('case or unit')
        dt=datetime.fromisoformat(r['known'])
        if dt.isoformat()!=r['known'] or dt.tzinfo or dt>datetime.fromisoformat(cut):raise ValueError('evidence cut')
        if not all(r[k].isascii() and r[k].isdecimal() for k in ('other','recovery')):raise ValueError('number')
        out[r['case']]=matrix(r['seller'],r['cover'],int(r['other']),int(r['recovery']))
    if not out:raise ValueError('empty')
    return out

def experiment():
    errors={}
    for k,v in [('unit','USD'),('known','2026-10-05T12:00:01'),('seller',''),('cover','draft')]:
        rows=source()
        rows[2][k]=v
        try:load(rows)
        except ValueError as e:errors[k]=str(e)
    return dict(cases=load(source()),exceptions=errors,bridge=[bridge(*x) for x in
        [(0,True,900),(350,True,550),(0,True,400),(0,False,400)]],
        translation=[group(),group(convert=True)])
if __name__=='__main__':print(json.dumps(experiment(),default=str,indent=2))
