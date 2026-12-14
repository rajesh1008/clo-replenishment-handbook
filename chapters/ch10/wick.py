"""W10 timing in UTC integer minutes after midnight on December dates, amounts in USD."""
def boundary(days,pay=21):
    prior=sorted(set(d for d in days if d<pay))
    if len(prior)<3:raise ValueError('calendar incomplete')
    return prior[-3],prior[-2]
def route(days,trade,due,approved=None,reserved=None,amount=0):
    end,nxt=boundary(days)
    if any(d not in days or not 540<=t<=960 for d,t in (trade,due)) or due<trade:return 'invalid'
    if trade[0]>end:return 'outside'
    if due[0]<=end:return 'ordinary'
    if due[0]!=nxt:return 'outside'
    if approved is None or reserved is None:return 'refer'
    if any(d not in days or not 540<=t<=960 for d,t in (approved,reserved)):return 'invalid'
    return 'carry' if approved<trade<=reserved<=(end,960) and amount==4000000 else 'fail'
def slots(approval=931,lag=5):
    return [t for t in range(540,961) if approval<t and t+lag<=960]
def run():
    days=[11,14,16,17,18,21]
    windows=[boundary([d for d in days if d!=exception]) for exception in [None,16,17]]
    results=[route(days,(16,930),(17,600),(16,a),(16,935),4000000) for a in [937,929,930]]
    return windows,results,slots()[0],slots()[-1],len(slots()),[t for t in slots() if t%15==0]
if __name__=='__main__':print(run())
