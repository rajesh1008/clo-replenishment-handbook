import unittest,csv
from pathlib import Path
from ic12 import *
from oracle12 import paper
class Interest(unittest.TestCase):
    def test_key(self):
        with (Path(__file__).resolve().parents[1]/'evidence/ic12-key.csv').open() as f:
            key=list(csv.reader(f))[1:]
        for r,d in zip(key,run(),strict=True):
            self.assertEqual(sorted(r[1].split('+')),d['refs'])
            self.assertEqual(list(map(int,r[2:])),[d['gross'],d['principal'],sum(list(d['paid'].values())[:2]),*d['due'],*[v/100 for v in d['margin_cents']],d['retired'],d['equity'],d['closing']])
    def test_boundary(self):
        rows=read()
        rows[3].update(credit=CUT[1],known=CUT[1])
        self.assertEqual([d['gross'] for d in run(rows)],[1780000,1708000])
        self.assertEqual(run(rows[::-1]),run(rows))
    def test_pending(self):
        rows=read()
        rows[3]['credit']=CUT[1]
        with self.assertRaisesRegex(ValueError,'allocation pending'):run(rows)
    def test_inventory(self):
        r=read()
        for a in [r[:-1],r+r[:1],r[:4]+r[:1]]:
            with self.assertRaisesRegex(ValueError,'inventory'):run(a)
    def test_broken(self):
        for change in [dict(total=1),dict(principal=-1),dict(interest=True),dict(credit=202612321200),dict(credit=CUT[0]),dict(known=202612150000)]:
            r=read()
            r[1].update(change)
            with self.assertRaises(ValueError):run(r)
    def test_wrong_but_balanced(self):
        r=read()
        r[1].update(interest=250000,principal=0)
        self.assertEqual(run(r)[0]['equity'],170000)
        self.assertNotEqual(run(r)[0],run()[0])
    def test_equal(self):
        for x in range(30001):
            d=distribute(1740000+x)
            self.assertEqual(d['equity'],0 if x<10000 else 140000+x)
    def test_waiver(self):
        self.assertEqual([distribute(1740000,waiver=w)['margin_cents'][1] for w in [0,10000,20000]],[-2000000,-1000000,0])
    def test_correction(self):
        for x in [310,311]:
            r=read()
            r[-1].update(interest=1708000-x,principal=x)
            d=run(r)[1]
            self.assertEqual((d['equity'],d['retired']),(149790,0) if x==310 else (0,149789))
    def test_domain(self):
        for s in [0,1,2.0,True,-200]:
            with self.assertRaises(ValueError):distribute(1,s)
    def test_short(self):
        d=distribute(1599999)
        self.assertEqual((d['state'],d['unpaid']['M']),('short',1))
        self.assertEqual(distribute(1600000)['state'],'divert')
    def test_excess(self):
        d=distribute(420000,200)
        self.assertEqual((d['held'],d['state']),(19797,'refer excess'))
    def test_bridge(self):
        self.assertEqual([distribute(g,s)['margin_cents'][1] for g in (1740000,1748000) for s in (80000000,79860000)],[-1000000,-769000,-200000,31000])
    def test_senior_binding(self):
        d=distribute(1450000,80000000,100000)
        self.assertLess(d['margin_cents'][0],0)
        self.assertGreater(d['margin_cents'][1],0)
        self.assertEqual(d['retired'],147000)
        self.assertEqual(paper(1450000,80000000,100000)[1],147000)
class Stop(unittest.TestCase):
    def test_last(self):
        from stop12 import search
        a,b,*cash=search(1649000)
        self.assertEqual((a[2],b[2],cash),(-10,320,[60800,88200,0]))
        self.assertIsNone(search(1649000,wrong=True)[1])
    def test_hold(self):
        from stop12 import search
        self.assertEqual(search(1639999)[2:],(139800,0,199))
        with self.assertRaises(ValueError):search(1499999)
