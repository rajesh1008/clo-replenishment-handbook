import unittest
from fractions import Fraction as F
from itertools import product
from distribution import current,second,expenses,assessment,records,route,solve,MEASURE

class DistributionTests(unittest.TestCase):
    def test_sources(self):
        for i,p,r in product(range(1700,2102),[0,180,249,250,3000,3249,3250,5000],'RT'):
            x=current(i,p,r)
            self.assertEqual(x['ordinary']+x['extra']+x['unpaid'],400)
            self.assertEqual(x['unpaid'],max(0,2100-i-(min(p,250) if r=='T' else 0)))
            self.assertEqual(x['cash'],max(0,p-x['extra']-3000))
            self.assertEqual(x['principal']+x['debt'],80000)
            self.assertEqual(1700+400-x['unpaid']+x['equity']+x['principal']+x['cash'],i+p)
    def test_refer(self):
        for args in [(1699,5000,'T'),(1850,5000,None),(1850,-1,'T'),(1850,False,'R')]:
            with self.assertRaises(ValueError):current(*args)
    def test_two_dates(self):
        for r,amount,debt in [('T',360,75250),('R',110,75000)]:
            b=second(r,2400)
            self.assertEqual((b['equity'],b['debt']),(amount,debt))
            self.assertEqual(b['external']+6850-current(1850,5000,r)['cash'],9250)
        self.assertEqual(second('R',1820)['unpaid'],[70,400])
        self.assertEqual(second('R',1820,False)['unpaid'],[250,220])
    def test_invoice(self):
        for i in range(2100,2301):
            for r in ('E','E2'):
                a,b,p,e=expenses(i,'pass',r)
                self.assertEqual(a,min(i-2000,140 if r=='E' else 100))
                self.assertEqual(a+b,140)
                self.assertEqual(a+p+e,i-2000)
                self.assertEqual(expenses(i,'fail',r),[100,40,i-2100,0])
    def test_cure(self):
        for a in (96000,97000,98999,99000,105000):
            for k in [0,900,1818,1819,2500]:
                # Exhaustive candidate balances with exact rational comparison.
                sufficient=[n for n in range(k+1) if F(a,90000-n)>=F(11,10)]
                t=route(a,k,'Restore')
                self.assertEqual(t['senior'],min(sufficient,default=k))
                self.assertEqual(t['met'],bool(sufficient))
                self.assertEqual(t['equity']+t['senior']+t['held'],k)
                self.assertEqual(route(a,k,'Sweep')['senior'],k if a<99000 else 0)
        self.assertEqual(route(97000,2500,'Restore')['equity'],681)
        self.assertEqual(route(99000,2500,'Restore',91819)['equity'],681)
        self.assertEqual(route(0,81000,'Restore')['held'],1000)
    def test_time(self):
        for cut,v in [('09:00:00',2500),('09:06:59',2500),('09:07:00',681),('09:15:00',681)]:
            self.assertEqual(assessment(reversed(records),cut)[1]['equity'],v)
        for t,v in [('09:00:00',681),('09:00:01',2500)]:
            self.assertEqual(assessment(records+[(8,MEASURE,t,8000)],'09:00:00')[1]['equity'],v)
        with self.assertRaisesRegex(ValueError,'conflicting'):
            assessment(records+[(8,MEASURE,'09:12:00',7000)],'09:15:00')
        with self.assertRaisesRegex(ValueError,'missing'):assessment(records,'08:41:59')
    def test_inverse(self):
        self.assertEqual(len(list(solve())),251)
        self.assertEqual(list(solve(observed=240)),[(90,160)])
        self.assertEqual(list(solve(observed=100)),[])
        self.assertEqual(list(solve(observed=150)),[(0,250)])
        self.assertEqual(list(solve(1540,480,360,1660,300)),[(180,180)])
        for a,b,p,i in product(range(6),repeat=4):
            expected=[(x,y) for x in range(a+1) for y in range(b+1) if x+y==p and a+b-x-y==i]
            self.assertEqual(list(solve(a,b,p,i)),expected)
    def test_zero_is_evidence(self):
        self.assertEqual(list(solve(3,2,3,2,0)),[(1,2)])
        self.assertEqual(list(solve(3,2,3,2)),[(1,2),(2,1),(3,0)])

