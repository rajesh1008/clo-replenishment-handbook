import unittest
from desk import river,read,accrue,SOURCE,date,F
from stack import histories,collect,losses,study
from reserve import Desk,exercise
class Batch(unittest.TestCase):
    def test_river(self):
        r=river()
        self.assertEqual((r['gross_coupon'],r['principal_receipt'],r['interest_receipt'],r['free'],r['gap']),(23250,900000,13950,660000,15000))
        self.assertEqual(river(price=670000)['gap'],10000)
        self.assertEqual(river(reserve=225000)['state'],'FUNDED_ONLY')
    def test_gaps(self):
        x,y=read(SOURCE)
        for rows in [[x],[y],[x,(date(2026,3,14),*y[1:])],[x,x,y]]:
            with self.assertRaises(ValueError):accrue(rows,x[0],y[1])
        b=date(2026,3,14)
        extra=accrue([(x[0],b,*x[2:]),(b,*y[1:])],x[0],y[1])-23250
        self.assertEqual(extra*F(3,5),225)
    def test_marsh_calendar(self):
        def d(day):return date(2026,9,day) if day<=30 else date(2026,10,1)
        for pay,reset,expected in [(11,21,47500),(12,21,48000),(11,23,48000),(12,23,48500)]:
            self.assertEqual(accrue([(d(1),d(pay),12000000,600),(d(pay),d(reset),9000000,600),(d(reset),d(31),9000000,500)],d(1),d(31)),expected)
        self.assertEqual(accrue([(d(1),d(11),12000000,600),(d(11),d(16),9000000,600)],d(1),d(16)),27500)
    def test_loss_comparison(self):
        for lost,supported in [(F(3,5),1580000),(F(1,10),450000)]:
            bank=1800000*lost+min(500000,2700000*lost)
            self.assertEqual(bank,supported)
            self.assertEqual(bank+max(0,2700000*lost-500000),4500000*lost)
    def test_clock(self):
        self.assertEqual([r['possible'] for r in exercise()],[False,False,False,True,False])
        for x in [exercise(2970),exercise(version=2)]:self.assertFalse(any(r['possible'] for r in x))
    def test_payment(self):
        for n in [1,600000,1500000]:
            d=Desk()
            self.assertEqual(d.uncovered,1500000)
            d.credit('D41',4000000,20000)
            d.pay(n)
            self.assertEqual(d.free,2500000)
    def test_repeat_and_version(self):
        d=Desk()
        for _ in range(3):d.credit('D41',4000000,20000)
        with self.assertRaises(ValueError):d.credit('D41',4000001,20000)
        self.assertEqual(d.seq,40)
        self.assertFalse(d.release(1,'dealer',2940,2880,2940))
        self.assertTrue(d.release(1,'controller',2940,2880,2940))
        self.assertTrue(d.assign('one',3000000,41,2940))
        self.assertFalse(d.assign('two',100,41,2940))
        self.assertFalse(d.assign('two',3000000,42,2940))
        self.assertEqual(d.free,1000000)
    def test_all_envelopes(self):
        for total in range(101):
            paid=collect(total)
            self.assertEqual(sum(paid),total)
            self.assertEqual(tuple(a-b for a,b in zip((80,10,10),paid)),losses(100-total))
        for bad in [-1,101,1.5]:
            with self.assertRaises(ValueError):collect(bad)
    def test_boundary_dollars(self):
        for gross,mid in [(89999999,9999999),(90000000,10000000),(80000000,0)]:
            self.assertEqual(collect(gross,80000000,10000000,10000000),(80000000,mid,0))
    def test_matching_marginals(self):
        for xs in histories().values():
            for i in range(4):self.assertEqual(4*sum(i in row for row in xs),len(xs))
    def test_independent(self):
        out=study()
        for row in out.values():self.assertEqual(row['pool_mean'],'10')
        self.assertEqual(out['independent']['default_counts'],{0:81,1:108,2:54,3:12,4:1})
        self.assertEqual(out['independent']['mean_loss_millions_S_M_E'],[str(F(x,256)) for x in (140,670,1750)])
        self.assertEqual(out['cluster']['mean_loss_millions_S_M_E'],['5','5/2','5/2'])
        self.assertEqual(out['one_each']['mean_loss_millions_S_M_E'],['0','0','10'])
    def test_g4(self):
        from vote import tally
        t=('I',3)
        a=[('Ash',t,642),('Rowan',t,645)]
        self.assertEqual(tally(t,a),(36,80,'INSUFFICIENT'))
        self.assertEqual(tally(t,a,['Elmbridge']),(36,68,'CONSENT'))
        self.assertEqual(tally(t,a,['Ash']),(20,64,'INSUFFICIENT'))
        self.assertEqual(tally(t,a,disputed=True)[2],'HOLD')
        self.assertEqual(tally(t,a+[('Elmbridge',t,655)]),(48,80,'CONSENT'))
        self.assertEqual(tally(t,a+[('Elmbridge',t,662)]),(36,80,'INSUFFICIENT'))
        self.assertEqual(tally(('I',5),a),(0,80,'INSUFFICIENT'))
