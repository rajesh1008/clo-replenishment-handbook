"""Separate per-million tickets. No input files or engine in reference."""
from fractions import Fraction as F
def paper(choice,r,h=0):
    # annual coupon in bp, last year included, score, severity
    a=(max(250,r)+300,100,40)
    rows=[(a[0],1,*a[1:])]*20+[(a[0],3,*a[1:])]*30+[(r+450,4,400,60)]*30+[(None,2,100,50)]*10
    if choice=='H':rows+=[(r+700,2,900,70)]*h+[(r+700,7,900,70)]*(10-h)
    if choice=='L':rows+=[(r+400,3,400,50)]*10
    coupons=[c for c,t,g,l in rows if c!=None]
    n=len(rows)
    opening=[sum(t>=i for c,t,g,l in rows) for i in range(1,8)]
    return [F(sum(coupons),len(coupons))-r,F(sum(opening),n),F(sum(g for c,t,g,l in rows),n),100-F(sum(l for c,t,g,l in rows),n)]
def sweep():
    from quality13 import assess,load
    loans,dues=load()
    n=0
    for h in range(11):
        alt=[x for x in dues if x['id']!='H']
        if h:alt.append(dict(id='H',date='2029-03-22',amount=str(h)))
        if h<10:alt.append(dict(id='H',date='2034-03-22',amount=str(10-h)))
        for c in (('hold','L','H') if not h else ('H',)):
            allowed=[]
            for r in range(301):
                a=assess((loans,alt),c,r)
                b=paper(c,r,h)
                assert list(map(F,a['averages']))==b
                expected=[name for name,ok in zip(['spread','life','grade','recovery'],[b[0]>=380,b[1]<=3,b[2]<=270,b[3]>=50]) if not ok]
                assert expected==a['rejection']
                if not expected:allowed.append(r)
                n+=1
            print(c,h,len(allowed),max(allowed,default=None))
    print('matches',n)
if __name__=='__main__':sweep()
