from itertools import product
from oc11 import value,cure
from oracle11 import pair,search
def check():
    n=changes=0
    for p in range(1,21):
        for a,b in product(range(p+1),repeat=2):
            expected=pair(p,[a,b],93,90)
            for r,(x,ratio,ok) in zip('AB',expected):
                got=value(p,{'default':a,'discount':b},r)[0]
                assert (got,(93+got)*10>=990)==(x,ok)
            n+=1
            changes+=expected[0][-1]!=expected[1][-1]
    trials=0
    for c,s,m,pot,u in product(range(26),range(13),range(8),range(11),[1,2,5]):
        result=cure(c,s,m,pot,u)
        got=tuple(result[k] for k in ('payment','equity','held'))
        assert got==search(c,s,m,pot,u),(c,s,m,pot,u,got)
        assert sum(got)==pot
        trials+=1
    return n,changes,trials
if __name__=='__main__':print(check())
