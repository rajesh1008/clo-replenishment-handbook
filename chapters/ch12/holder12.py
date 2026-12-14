"""Read only after Harbour Bell. Values in exact local currency units."""
from fractions import Fraction as F
def bell(amended,correction):
    principal=60000+correction
    income=790000-principal
    early=0 if amended else 15000
    net=income-20000-early
    margin=net-600000*F(118,100)
    remaining=net-600000
    debt=remaining if margin<0 else 0
    blue=debt*F(2,5)
    red=debt-blue
    fee=early or min(15000,remaining-debt)
    equity=remaining-debt-(fee-early)
    assert principal+20000+fee+600000+red+blue+equity==790000
    return margin,red,blue,equity,(200000+blue)/4 if blue else F(50000)
if __name__=='__main__':
    for a,c,expected in [(True,0,(2000,0,0,95000,50000)),(False,0,(-13000,57000,38000,0,59500)),(True,2001,(-1,F(647994,10),F(431996,10),0,F(607999,10)))]:
        got=bell(a,c)
        assert got==expected
        print(a,c,*got)
    old,new=F(8000000)*3/200,F(8000000-14000)*3/200
    assert old==120000 and new==119790
    assert old*80-new*78==16800+239580==256380
    assert 121212*F(165,10000)<2000<121213*F(165,10000)
    print('Meridian coupon change in pence',new*78-old*80)
