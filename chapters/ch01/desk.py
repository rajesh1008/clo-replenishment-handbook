"""River Print. Source amounts USD. Calculations use rational USD, rounded to cents once."""
from datetime import date
from fractions import Fraction as F
from pathlib import Path
import csv,sys,json
SOURCE=Path(__file__).with_name('river.csv')

def read(path):
    with open(path,encoding='utf-8',newline='') as stream:
        rows=csv.DictReader(stream)
        if sorted(rows.fieldnames or [])!=sorted(['start','end','principal_usd','rate_bp']):raise ValueError('header')
        result=[]
        for r in rows:
            if None in r or None in r.values():raise ValueError('missing or extra field')
            result.append((date.fromisoformat(r['start']),date.fromisoformat(r['end']),int(r['principal_usd']),int(r['rate_bp'])))
        return result

def accrue(rows,start,end):
    cursor=start
    total=F(0)
    for a,b,p,bp in rows:
        if a!=cursor or b<=a:raise ValueError('interval break at '+cursor.isoformat())
        if p<0 or bp<0:raise ValueError('negative input outside fixture')
        total+=F(p*bp*(b-a).days,3600000)
        cursor=b
    if cursor!=end:raise ValueError('end date')
    return F(int(total*100+F(1,2)),100)

def river(path=SOURCE,price=675000,reserve=240000):
    rows=read(path)
    gross=accrue(rows,date(2026,3,1),date(2026,3,31))
    if len(rows)!=2 or rows[0][2]!=6000000 or rows[-1][2]!=4500000: raise ValueError('principal notice')
    share=F(3,5)
    principal=(rows[0][2]-rows[-1][2])*share
    coupon=gross*share
    variance=principal+coupon-913950
    if reserve<0 or price<=0:raise ValueError('invalid order')
    free=max(0,principal-reserve)
    return dict(unit='USD',principal_outstanding=rows[-1][2],gross_coupon=float(gross),principal_receipt=float(principal),interest_receipt=float(coupon),unexplained_claim=float(variance),free=None if variance else float(free),gap=None if variance else float(max(0,price-free)),state='RECONCILE' if variance else 'SHORT' if price>free else 'FUNDED_ONLY')
if __name__=='__main__':print(json.dumps(river(*sys.argv[1:]),indent=2))
