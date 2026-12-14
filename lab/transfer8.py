"""Chapter 8 conditional comparisons, after identity and time validation."""
from fractions import Fraction as F
from eligible import find_state
def transfer(rank,compass,beacon,complete,day='2031-06-30',buyer='W8'):
    """Hold permitted formation and currency fixed. None = confirmed absence if complete."""
    if buyer not in ('W8','Salt') or type(complete)!=bool:raise ValueError('scope')
    priority='pass' if rank in ('FIRST','SECOND') else find_state('rank',rank)
    term=find_state('maturity',day)
    if 'fail' in (priority,term):return 'fail'
    if compass in ('C','D') or beacon=='Three':return 'fail'
    if not complete or 'refer' in (priority,term):return 'refer'
    if compass not in ('A','B',None) or beacon not in ('One','Two',None):return 'refer'
    present=(compass is not None,beacon is not None)
    return 'pass' if (all(present) if buyer=='W8' else any(present)) else 'refer'
def advantage(p,missed=0):
    if type(p)!=F or not 0<=p<=1 or missed not in (0,210000):raise ValueError('domain')
    return (1-p)*70000+p*(-1930000-missed)
def experiments():
    for buyer in ['W8','Salt']:
        print(buyer,[transfer('SECOND','B',b,full,buyer=buyer) for b,full in [(None,False),(None,True),('Three',True),('Two',True)]])
    for m in (0,210000):
        print('missed',m,'break-even',F(70000,2000000+m),'at 3.3%',advantage(F(33,1000),m))
if __name__=='__main__':experiments()
