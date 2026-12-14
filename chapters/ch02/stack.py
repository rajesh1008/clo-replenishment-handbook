"""Chapter 2. Homogeneous monetary units within a call. Integers only."""
from itertools import product
from fractions import Fraction as F
from collections import Counter

def collect(cash,senior=80,middle=10,equity=10):
    caps=(senior,middle,equity)
    if any(type(i)!=int or i<0 for i in (cash,*caps)) or cash>sum(caps):raise ValueError('principal envelope')
    paid=[]
    for limit in caps:
        paid.append(min(cash,limit))
        cash-=paid[-1]
    return tuple(paid)

def losses(loss):
    if type(loss)!=int or not 0<=loss<=100: raise ValueError('loss')
    return (max(0,loss-20),min(10,max(0,loss-10)),min(loss,10))

def histories():
    return {'one_each':[(j,) for j in range(4)],
            'cluster':[(),(),(),(0,1,2,3)],
            'independent':[tuple(i for i,t in enumerate(tokens) if t==0) for tokens in product(range(4),repeat=4)]}
def study():
    out={}
    for label,trials in histories().items():
        n=len(trials)
        data=[losses(10*len(x)) for x in trials]
        means=[F(sum(z),n) for z in zip(*data)]
        out[label]=dict(draws=n,default_counts=dict(sorted(Counter(map(len,trials)).items())),mean_loss_millions_S_M_E=list(map(str,means)),senior_hit_count=sum(s>0 for s,m,e in data),pool_mean=str(sum(means)))
    return out
if __name__=='__main__':
    import json
    print(json.dumps(study(),indent=2))
