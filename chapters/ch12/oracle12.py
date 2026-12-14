from fractions import Fraction as F
def paper(g,s=80000000,m=10000000,w=10000):
    bills=[60000,50000-w,F(6*s,400),F(12*m,400)]
    before=[sum(bills[:j]) for j in range(5)]
    rest=[max(g-b,0) for b in before]
    paid=[a-b for a,b in zip(rest,rest[1:])]
    coverage=[F(g-before[2],bills[2]),F(g-before[2],sum(bills[2:]))]
    qualifies=coverage[0]>=F(6,5) and coverage[1]>=F(11,10)
    equity=rest[-1] if qualifies else 0
    held=max(rest[-1]-equity-s,0)
    return paid,rest[-1]-equity-held,equity,held
def grid():
    from ic12 import distribute
    n=0
    for s in [200,80000000,79860000]:
        for w in [0,10000,50000]:
            for g in [0,59999,60000,100000,110000,300201,1600000,*range(1737000,1751001)]:
                d=distribute(g,s,10000000,w)
                assert (list(d['paid'].values()),d['retired'],d['equity'],d['held'])==paper(g,s,10000000,w)
                assert sum(d['paid'].values())+d['retired']+d['equity']+d['held']==g
                n+=1
    return n
if __name__=='__main__':
    print(paper(1770000-30000))
    print(paper(1748000,79860000))
    print('comparisons',grid())
