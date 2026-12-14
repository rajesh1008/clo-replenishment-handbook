import csv,unittest
from period import packet,judge,session,draft,root,run,stamp
from boundary10 import census
class Period(unittest.TestCase):
    def setUp(self):self.p=packet()
    def test_key(self):
        with (root.parent.parent/'evidence/period-key.csv').open() as f:
            key={r['id']:[r['path'],r['status']] for r in csv.DictReader(f)}
        self.assertEqual(key,{i:judge(p)[:2] for i,p in self.p.items()})
    def test_early(self):
        x=self.p['P40']
        self.assertEqual(judge(x,111601),['carry','refer','?intake,?match'])
        self.assertEqual(judge(x,111604)[1],'pass')
        self.assertEqual(judge(dict(x,posted=111539))[1],'fail')
        self.assertEqual(judge(dict(x,intake=111600))[1],'pass')
    def test_fresh(self):
        x=self.p['R44']
        for a in [dict(credit=111600),dict(credit=140928),dict(consent=140927),dict(amount=3999999),dict(match='no'),dict(cause='sale')]:
            self.assertEqual(judge(dict(x,**a))[1],'fail')
        self.assertEqual(judge(dict(x,cause=None))[1],'refer')
        self.assertEqual(judge(x,140935)[1],'refer')
    def test_date(self):
        for x in [111560,'111540',220900]:
            with self.assertRaises(ValueError):stamp(x)
        with self.assertRaises(ValueError):judge(dict(self.p['F'],rule='R11'))
        self.assertFalse(session(151000))
    def test_census(self):
        self.assertEqual(census(),([863,1465,685],421,421))
    def test_cash(self):
        for c in range(13):
            for r in range(c+1):
                for d in range(c-r+1):
                    for n in range(13):
                        x=draft(c,r,d,n)
                        self.assertEqual(x['pay']+x['free_after']+r+d,c)
                        self.assertEqual(x['pay']+x['senior_after'],n)
                        self.assertEqual(x['free_after']*x['senior_after'],0)
                        self.assertGreaterEqual(min(x.values()),0)
        with self.assertRaisesRegex(ValueError,'uncovered 1'):draft(5,4,2,80)
        with self.assertRaises(ValueError):draft(5,-1,0,8)
    def test_traces(self):
        x=run()
        self.assertEqual(x['independent_opening_replays'],{'P40':6000000,'R44':6000000})
        self.assertEqual([v['cash_after'] for v in x['drafts'].values()],[0,4000000,0,0,0])
        self.assertEqual(draft(10,4,0,5)['free_after'],1)
    def test_cost(self):
        from fractions import Fraction as F
        self.assertEqual(F(4000000*6*66,100*360*24),F(5500,3))
        self.assertEqual(4000000*101//100,4040000)
        self.assertEqual(4000000*100//101//100000,39)
    def test_wick(self):
        import wick
        self.assertEqual(wick.run(),([(16,17),(14,17),(14,16)],['fail','carry','fail'],932,955,24,[945]))
        self.assertEqual(wick.route([11,14,16,17,18,21],(11,940),(14,600)),'ordinary')
        self.assertEqual(wick.route([11,14,17,18,21],(16,930),(17,600)),'invalid')
        self.assertEqual(wick.route([11,14,16,17,18,21],(17,600),(17,650)),'outside')
    def test_examtwo(self):
        for face,expected in [(4000,(9996080,4996080,90004000,3004000)),(4000000,(6080000,1080000,94000000,7000000))]:
            price=face-face//50
            self.assertEqual((10*10**6-price,5*10**6-price,90*10**6+face,3000000+face),expected)
        self.assertEqual([1542<=intake<=1555<=1600 for intake in [1554,1601]],[True,False])
        self.assertEqual(5000000-2000000*99//100,3020000)
        self.assertEqual([t>=1512 for t in [1508,1515]],[False,True])
        self.assertEqual([16 in ds[:2] for ds in [[14,16,17],[14,15,16,17]]],[True,False])
