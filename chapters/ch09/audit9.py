from concentration import sheet,sale
from itertools import product
from collections import Counter
def audit():
    states=Counter()
    errors=Counter()
    for p,h,i,j,u,v,k in product(*([[0,1]]*6+[range(4)])):
        b=[t for t,on in zip(['TP4','TP3','I4','I3','H4','H1'],[p,h,i,j,u,v]) if on]
        if 4*p+3*h+4*i+3*j+4*u+v>10+4*k:
            states['funding']+=1
            continue
        q,x=(sheet(rule,b,sale[:k]) for rule in ['Q9','I9'])
        states[q['status']+'/'+x['status']]+=1
        for row in (q,x):
            # Intentionally split G17 by legal borrower. All other names <= 4m
            bad=(2+4*p)*100<=7*(row['base']//1000000) and row['health_room_cents']>=0
            if bad and row['status']=='fail':errors[row['rule']]+=1
    return states,errors
if __name__=='__main__':print(audit())
