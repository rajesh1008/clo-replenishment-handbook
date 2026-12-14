"""One identified receipt and R17, USD. Times are seconds after 10.00 UTC."""
from dataclasses import dataclass,field
@dataclass
class Desk:
    version:int=1
    bank:int=0
    interest:int=0
    protected:int=1500000
    receipts:dict=field(default_factory=dict)
    assigned:dict=field(default_factory=dict)
    seq:int=39
    @property
    def free(self):return max(0,self.bank-self.protected-sum(self.assigned.values()))
    @property
    def uncovered(self):return max(0,self.protected+sum(self.assigned.values())-self.bank)
    def credit(self,ref,p,i):
        if ref!='D41' or min(p,i)<0:raise ValueError('receipt')
        if ref in self.receipts:
            if self.receipts[ref]!=(p,i):raise ValueError('conflicting receipt')
            return
        self.receipts[ref]=(p,i)
        self.bank+=p
        self.interest+=i
        self.seq+=1
    def pay(self,amount):
        if not 0<amount<=min(self.bank,self.protected):raise ValueError('payment')
        self.bank-=amount
        self.protected-=amount
        self.seq+=1
    def release(self,v,role,now,effective,seen):
        if v!=self.version or role!='controller' or now<max(effective,seen) or not self.protected:return False
        self.protected=0
        self.seq+=1
        return True
    def assign(self,key,amount,seq,start):
        # Paper sequence exercise, single writer. No concurrent service.
        if seq!=self.seq or key in self.assigned or not 0<amount<=self.free or start+30>=50*60:return False
        self.assigned[key]=amount
        self.seq+=1
        return True
def exercise(seen=2940,version=1):
    ledger=Desk(version)
    result=[]
    for t in [2700,2760,2880,2940,2970]:
        if t>=2760: ledger.credit('D41',4000000,20000)
        ledger.release(1,'controller',t,2880,seen)
        result.append(dict(second=t,confirmed=ledger.bank,reserved=ledger.protected,available=ledger.free,uncovered=ledger.uncovered,possible=ledger.free>=3000000 and t+30<3000))
    return result
