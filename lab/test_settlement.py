from settle import *
from itertools import product
import unittest

class Settlement(unittest.TestCase):
    def test_wire(self):
        self.assertEqual(price(),(1950000,15000,1965000))
        self.assertEqual(price(1980000)[2],1945350)
        self.assertEqual(price(quote=9675)[2],1950000)
        self.assertEqual(price(days=89)[2],1994500)
        with self.assertRaises(ValueError):price(-1)
    def test_clock(self):
        for t,ready,p in product(range(50350,50390),[0,50369,50370,50380],[12000,14999,15000,40000]):
            self.assertEqual(can_bind(50000,t,ready=ready,principal=p),t<=50369 and ready<=50369 and p>=15000)
        self.assertFalse(can_bind(None,None))
        self.assertFalse(can_bind(50160,50520))
        with self.assertRaises(ValueError):can_bind(50160,50000)
    def test_cut(self):
        x=replay(source(),'2026-10-05T10:10:00')
        self.assertEqual([v['message'] for v in x],['m1','m2','m3','m4','m6','m7'])
        self.assertEqual([v['free'] for v in x],[1950000,1950000,1990000,25000,25000,25000])
        self.assertEqual((x[-1]['kiln'],x[-1]['open_payment'],x[-1]['hold']),(0,1965000,True))
        self.assertEqual(replay(source(),'2026-10-05T10:17:00')[-1]['kiln'],2000000)
    def test_replay(self):
        rows=source()
        self.assertEqual(replay(rows),replay(rows[::-1]))
        for r in replay(rows):
            cash=r['principal']+r['interest']
            marked=r['mill']+r['agent']+cash+r['open_payment']+r['kiln']+r['bought']
            self.assertEqual(marked,2040000+(50000 if r['kiln'] else 0)+r['interest'])
        last=replay(rows)[-1]
        self.assertEqual(last['principal']+last['interest'],2000000+40000+45000-1965000)
        self.assertEqual((last['bought'],last['principal'],last['interest']),(0,90000,30000))
    def test_conflict(self):
        for field,value in [('movement','P43'),('usd','1964999'),('message','m1'),('known','2026-10-05T10:01:00')]:
            x=source();x[6][field]=value
            with self.assertRaises(ValueError):replay(x)
        for k in range(4):
            x=source();del x[k]
            with self.assertRaises(ValueError):replay(x)
    def test_split_cash(self):
        for days,rate,principal,interest in product(range(91),[9725,9750,9800],[0,1960000,1990000],[0,13000,14000]):
            unit=25*days
            expected=min(20,principal//(rate*10),interest//unit if unit else 20)
            self.assertEqual(split(principal,interest,rate,days)[0],expected)
        self.assertEqual(split(1990000,13000),(17,332500,250))
        self.assertEqual(split(1960000,13000,9800,28),(18,196000,400))
        self.assertEqual(split(1960000,14000,9800,28),(20,0,0))
    def test_receive(self):
        for n in range(45001):
            p,i,left=recover(15000,n)
            self.assertEqual((p+i,left+p,i),(n,15000,max(0,n-15000)))
        self.assertEqual(recover(3000,3000,False),(0,3000,3000))
        self.assertEqual(recover(3000,20000),(3000,17000,0))
    def test_paydown(self):
        for elapsed in range(30):
            from datetime import timedelta
            a=paydown((date(2026,9,5)+timedelta(days=elapsed)).isoformat())
            self.assertEqual(a['total_coupon'],500*elapsed+450*(90-elapsed))
            self.assertEqual(a['measure'],97000000+45000)
            self.assertEqual(a['available'],25000+196500)
        self.assertEqual(paydown('2026-10-02')['retired_interest'],1350)
    def test_three_days(self):
        self.assertEqual(delay(3,False),(1966500,28500,F('589.5')))
        self.assertEqual(delay(3,True),(1965000,30000,F('589.5')))
        self.assertEqual(delay(3,False)[0]-1965000-delay(3,False)[2],F('910.5'))
    def test_timing_contradictions(self):
        # Timestamped evidence arrives in the usual order, but purports to
        # describe events that took place too soon or on a different date.
        for i,field,t in [(1,'effective','2026-09-30T13:43:59'),
                          (2,'effective','2026-09-30T13:55:59'),
                          (2,'known','2026-10-01T09:10:31'),
                          (5,'effective','2026-10-04T10:02:00'),
                          (7,'effective','2026-12-03T12:00:00')]:
            rows=source()
            rows[i][field]=t
            with self.subTest(i=i),self.assertRaises(ValueError):replay(rows)
        rows=source()
        rows[2]['known']='2026-10-01T09:10:30'
        self.assertEqual(replay(rows)[3]['reserve'],1965000)
