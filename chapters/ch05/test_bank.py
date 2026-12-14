import unittest
from bank import *
from itertools import product

# Independent loss allocation from below, in fifths of USD thousands
def oracle(who,contract,x,r):
    missing=2000-20*r
    retained={'none':missing,'band':min(100,missing)+max(missing-700,0),'full':0}[contract]
    def loss(total):
        if total<=10000:return 0
        if total>=20000:return 10000
        return total-10000
    movement=loss(x)-loss(x+retained-50)
    return F(movement,5)+(retained-50 if who=='Larch' else 0)

class Bank(unittest.TestCase):
    def test_grid(self):
        for (who,t),x,r in product([('Slate','none'),('Larch','none'),('Larch','band'),('Larch','full')],
                [0,9000,9250,9500,9999,10000,10001,12000,19250,19500,19999,20000,20001,21000,94960],range(101)):
            y=matrix(who,t,x,r)
            self.assertEqual(y['advantage'],oracle(who,t,x,r))
            self.assertEqual(sum(y['buy_queue']),95050-x+20*r+y['payment'])
            self.assertEqual(sum(y['keep_queue']),97000-x)
            self.assertEqual(y['vehicle_gain'],50)
    def test_matrix(self):
        a=load(source())
        self.assertEqual([x['advantage'] for x in a.values()],[-150,600,120,-40,150])
        self.assertEqual(a['Dealer']['buy_queue'],a['Direct']['buy_queue'])
        self.assertEqual(a['Letter']['buy_queue'],[77000,7850,0])
        self.assertEqual(a['Letter']['bank_wire'],1965)
    def test_cover(self):
        for r,p in [(96,0),(95,0),(94,20),(65,600),(64,600)]:
            self.assertEqual(matrix('Larch','band',12000,r)['payment'],p)
        self.assertEqual(matrix('Larch','band',21000,60)['note_change'],0)
    def test_evidence(self):
        for k,v in [('unit','USD'),('known','2026-10-05T12:00:01'),('cover',''),('seller','dealer'),('case','Direct'),('recovery','101'),('other','94961')]:
            rows=source()
            rows[2][k]=v
            with self.assertRaises(ValueError):load(rows)
        with self.assertRaises(ValueError):matrix('Slate','full',12000,60)
        with self.assertRaises(ValueError):matrix('Larch','none',True,0)
    def test_bridge(self):
        for n in range(901):
            for remaining in {0,900-n,(900-n)//2}:
                for ok in (True,False):
                    a=bridge(n,ok,remaining)
                    self.assertEqual(a['loss']+a['repaid'],a['draw'])
                    self.assertEqual(a['left']+a['repaid'],remaining)
                    self.assertEqual(a['draw']+a['unfunded']+min(n,600),600)
                    self.assertEqual(a['loss'],max(0,600-n-remaining) if ok else 0)
        self.assertEqual(bridge(0,False,400)['unfunded'],600)
        self.assertEqual(bridge(350,True,550)['draw'],250)
        with self.assertRaises(ValueError):bridge(350,True,551)
    def test_sterling(self):
        for a,b,c in product(range(60,101),range(60,101),[False,True]):
            g=group(a,b,c)
            self.assertEqual(g['fx']+g['principal']+g['early'],g['delta'])
        self.assertEqual(group()['delta'],-80)
        self.assertEqual(group(convert=True)['new'],F(5475,2))
    def test_tickets(self):
        def receipt(x,r):return matrix('Slate','none',x,r)['advantage']
        self.assertEqual(9*receipt(9000,100)+receipt(12000,60),-150)
        self.assertEqual(8*receipt(9000,100)+receipt(9000,60)+receipt(12000,100),10)
        self.assertEqual(9*receipt(12000,100)+receipt(12000,60),-60)
    def test_coupon(self):
        for day,earn in [(0,0),(60,30)]:
            def gain(r):return 1950-20*r-earn
            self.assertEqual((9*gain(100)+gain(60))//10,30-earn)
            self.assertEqual(1965000*3*day//36000,9825 if day else 0)
    def test_paper(self):
        cases=load(source())
        with Path(__file__).with_name('perspective-answer.csv').open() as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(set(cases),{r['case'] for r in rows})
        for r in rows:
            q=cases[r['case']]
            self.assertEqual([q['direct'],q['bank_wire'],q['payment'],q['keep_queue'][1]/5,q['buy_queue'][1]/5,q['vehicle_gain'],q['advantage']],
                [int(r['loan_after']),int(r['clean_in'])+int(r['interest_in']),int(r['support_paid']),int(r['note_keep']),int(r['note_buy']),int(r['vehicle_projected'])-int(r['vehicle_start']),int(r['bank_change'])])
    def test_exam_packets(self):
        for loans,cash,senior,middle,price,accrued,loss,collect,share,seller,investor in [
          (12000,1000,10000,2000,980,5,1200,500,4,360,-120),
          (8000,600,6500,1500,570,6,700,450,3,80,-40)]:
            open_cash=cash-price-accrued
            old=min(middle,loans-loss+cash-senior)
            new=min(middle,loans-loss+collect+open_cash+accrued-senior)
            self.assertEqual(F(new-old,share),investor)
            self.assertEqual(price-collect+investor,seller)
