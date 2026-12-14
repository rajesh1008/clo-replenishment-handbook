import unittest
from tape import *
from itertools import product
def at(d,a='12:00',b='12:00'):
    return snapshot(d,'2026-11-02T'+a,'2026-11-02T'+b)
class Tape(unittest.TestCase):
    def test_grid(self):
        for q,day,fee in product([9600,9700,9950,10000,10200],range(91),[0,2950000,2950001]):
            got=size(10000000,'cash',q,day,fee)
            # independently enumerate whole tickets and compare using scaled cents
            possible=[n for n in range(1,121) if n*100000*(36*q+90*day)*100+fee*360000<=10**9*360000]
            self.assertEqual(got['lots'],max([0]+possible))
    def test_request(self):
        raw=source()['raw']
        self.assertEqual(quote(raw,'2026-09-28T10:20')['lots'],102)
        for t in ('10:19','11:00'):
            with self.assertRaises(ValueError):quote(raw,'2026-09-28T'+t)
        self.assertEqual(size(10000000,'face')['clean'],9700000)
        self.assertEqual(size(10000000,'cash')['clean'],9991000)
        for basis in ('face','unknown'):
            with self.assertRaises(ValueError):size(10050000,basis)
        self.assertEqual(size(0,'cash',charge_cents=1)['cents'],0)
        self.assertEqual([size(10000000,'cash',days=t)['lots'] for t in [3,4,41,42,80,81]],[103,102,102,101,101,100])
    def test_fills(self):
        self.assertEqual(splits(),(102,8500,60,42))
        self.assertEqual(splits(50),(102,4500,52,50))
        self.assertEqual(splits(60),(101,97250,41,60))
        for m in range(1,61):
            n,left,e,w=splits(m)
            self.assertEqual(n,102 if m<60 else 101)
            self.assertEqual(left,10000000-n*97750-w*500)
            self.assertEqual(w,max(m,42))
    def test_schedule(self):
        d=source()
        self.assertEqual(at(d,'08:59')['outstanding'],10200000)
        with self.assertRaises(ValueError):at(d,'09:00','09:04')
        for b,face,est,matched in [('10:00',9384000,8820960,0),('11:14',9384000,8820960,0),('11:15',9180000,8629200,0),('11:19',9180000,8629200,0),('11:20',9180000,8629200,1020000)]:
            a=at(d,'10:00',b)
            self.assertEqual((a['outstanding'],a['estimate'],a['matched']),(face,est,matched))
        self.assertEqual(at(d),at({k:v[::-1] for k,v in d.items()}))
        self.assertEqual(at(d)['accrued']+at(d)['clean'],9991500)
        self.assertEqual(at(d)['estimate']+1020000-at(d)['clean'],-265800)
    def test_reject(self):
        for table,i,k,v in [('notice',1,'rev','3'),('notice',1,'operation','delta'),('notice',0,'effective','2026-11-02T08:59'),('fill',0,'face','1'),('cash',0,'usd','816000'),('cash',0,'ref','R11'),('cash',0,'deal','M'),('fill',1,'ref','E60'),('mark',0,'price','94.0')]:
            d=source()
            d[table][i][k]=v
            with self.subTest(k=k),self.assertRaises(ValueError):at(d)
        d=source()
        d['notice'][0]['known']='2026-11-02T11:16'
        with self.assertRaises(ValueError):at(d,'10:00','11:15')
        self.assertEqual(at(d,'10:00','11:16')['outstanding'],9180000)
    def test_marks(self):
        d=source()
        d['mark'][1]['price']='0'
        self.assertEqual(at(d)['estimate'],0)
        d['mark'].append(dict(d['mark'][1],ref='M3',price='9500'))
        self.assertIsNone(at(d)['estimate'])
        d['mark']=d['mark'][:1]
        self.assertIsNone(at(d)['estimate'])
    def test_equal_amounts(self):
        d=source()
        d['notice']=[dict(d['notice'][0],ref=r,usd='510000') for r in ('R10','R11')]
        d['cash']=[dict(d['cash'][0],ref=r,usd='510000') for r in ('R10','R11')]
        self.assertEqual(at(d)['matched'],1020000)
        self.assertEqual(at(d)['outstanding'],9180000)
    def test_reed(self):
        for denom,expected,left in [(100000,41,51750),(125000,33,29750)]:
            allowed=[n for n in range(1,51) if n*(denom*96//100+250)+2000<=4000000]
            self.assertEqual((max(allowed),3998000-max(allowed)*(denom*96//100+250)),(expected,left))
        self.assertEqual(20*100000*93*78//10000,1450800)
    def test_reassessment(self):
        for price,interest,n,left,remaining in [(96,950000,40,350000,0),(94,950000,40,426000,0),(96,1045000,43,76400,23750),(94,1045000,44,68800,0)]:
            lots=[k for k in range(1,51) if k*950*price+2000<=4000000 and k*95000*6*15<=interest*360]
            self.assertEqual((max(lots),3998000-n*950*price,interest-n*23750),(n,left,remaining))
    def test_cash_authorities(self):
        feasible=[n for n in range(121) if 97000*n<=10000000 and 750*n<=75000]
        self.assertEqual(max(feasible),100)
        self.assertEqual(102*97000+102*750,9970500)
        self.assertEqual(101*98000+101*500,9948500)
