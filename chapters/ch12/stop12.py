"""P12 only. Input is net USD after fees. Coupons must have been provided for."""
def search(net,s=80000000,m=10000000,wrong=False):
    if any(type(x)!=int for x in (net,s,m)) or s<200 or s%200 or m<=0 or m%100:
        raise ValueError('domain')
    pot=net-s*3//200-m*3//100
    if pot<0:raise ValueError('short')
    maximum=min(pot//200,s//200-1)
    last=None
    for n in range(maximum+1):
        ref=(s-200*n)*3//200
        base=100*(net-200*n if wrong else net)
        row=(n,base-120*ref,base-110*(ref+m*3//100))
        if min(row[1:])>=0:
            return last,row,200*n,pot-200*n,0
        last=row
    return last,None,200*maximum,0,pot-200*maximum
def direct(net,s=80000000,m=10000000):
    from fractions import Fraction as F
    from math import ceil
    a=F(6*s,400)
    b=F(12*m,400)
    needed=max(0,ceil((a*F(6,5)-net)/F(18,5)),ceil(((a+b)*F(11,10)-net)/F(33,10)))
    free=net-a-b
    cap=min(s-200,free//200*200)
    return (200*needed,free-200*needed,0) if cap>=200*needed else (cap,0,free-cap)
if __name__=='__main__':
    for x in [1649000,1640000,1639999,1650000]:
        print(x,search(x))
    print('wrong basis',search(1649000,wrong=True))
    n=0
    for m in [100000,10000000]:
        for g in range(1500000,1650201,17):
            assert search(g,m=m)[2:]==direct(g,m=m)
            n+=1
    print('comparisons',n)
