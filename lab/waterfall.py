"""Section 3.1. USD thousands. Fixed coupons supplied separately from balances."""
import json

def validate(result, interest, principal, debt):
    if result not in ('pass','fail'):
        raise ValueError('signed result required')
    if any(type(x) is not int or x<0 for x in (interest,principal,debt)):
        raise ValueError('expected whole non-negative thousands')
    if interest<2100:
        raise ValueError('shortfall outside W1 to W5')
    
def allocate(result,interest=3000,principal=5000,debt=80000):
    validate(result,interest,principal,debt)
    cash={'interest':interest,'principal':principal}
    trace=[]
    def book(rule,source,kind,amount):
        nonlocal debt
        cash[source]-=amount
        if kind=='senior principal':
            debt-=amount
        trace.append([rule,source,kind,amount,cash['interest'],cash['principal'],debt])
    book('W1','interest','fees',100)
    book('W2','interest','senior coupon',1600)
    book('W3','interest','mezzanine coupon',400)
    if result=='fail':
        book('W4','interest','senior principal',min(cash['interest'],debt))
    else:
        book('W4','interest','equity',cash['interest'])
    book('W5','principal','senior principal',min(3000,debt,principal))
    return trace

def review(trace,result,interest=3000,principal=5000,debt=80000):
    """Closed-form entitlements and cumulative checks, no call to allocate."""
    validate(result,interest,principal,debt)
    excess=interest-2100
    draw=0 if result=='pass' else debt-max(0,debt-excess)
    limit=min(principal,3000)
    use=limit-max(0,limit-(debt-draw))
    amounts=[100,1600,400,excess if result=='pass' else draw,use]
    kinds=['fees','senior coupon','mezzanine coupon',
           'equity' if result=='pass' else 'senior principal','senior principal']
    if len(trace)!=5: raise ValueError('missing or duplicate instruction')
    for i,row in enumerate(trace):
        if row[:4]!=['W'+str(i+1),'interest' if i<4 else 'principal',kinds[i],amounts[i]]:
            raise ValueError('entitlement')
        if row[4:]!=[interest-sum(amounts[:min(4,i+1)]),principal-(use if i==4 else 0),
                     debt-(draw if i>=3 else 0)-(use if i==4 else 0)]:
            raise ValueError('balance or register')
    return True

def packet():
    out={'columns':['rule','source','claim','paid','interest left','principal left','senior left']}
    for result in ('pass','fail'):
        out[result]=allocate(result)
        review(out[result],result)
    return out

if __name__=='__main__':
    print(json.dumps(packet(),indent=2))
