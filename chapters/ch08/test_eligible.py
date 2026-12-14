from eligible import *
from fractions import Fraction as F
from collections import Counter
import unittest
def item(rows=None,i='TP4',**kw):return run(rows,**kw)['results'][i]
def edit(ref,**kw):
    return [dict(r,**kw) if r['ref']==ref else r for r in read('observations')]
class Eligibility(unittest.TestCase):
    def test_grid(self):
        counts=Counter()
        wrong=0
        for row in product(['pass','fail','refer'],repeat=5):
            actual=combine(row)
            expected=oracle(row)
            self.assertEqual(expected,actual)
            counts[actual]+=1
            wrong+=('fail' not in row and expected!='pass')
        self.assertEqual((counts,wrong),({'pass':1,'fail':211,'refer':31},31))
        for x in [[],['pass']*4,['pass']*4+['maybe']]:
            with self.assertRaises(ValueError):combine(x)
    def test_inventory(self):
        a=run()
        self.assertEqual(a,run(read('observations')[::-1],offers=read('offers')[::-1]))
        self.assertEqual(a['excluded'],['RM5G','RM5N','TP3R','TP4N'])
        r=a['results']
        self.assertEqual({k:v['status'] for k,v in r.items()},dict(TP4='refer',FC6='fail',HC8='pass',BD2='pass',RM5='refer'))
        self.assertEqual([k for k in r if r[k]['survives']],['BD2'])
        self.assertEqual((r['HC8']['health'],r['HC8']['remaining']),(26000000,4000000))
        self.assertEqual(r['FC6']['fields']['grade']['state'],'refer')
        self.assertEqual(sum(y['state']=='refer' for x in r.values() for y in x['fields'].values()),3)
        for offers in [[],read('offers')[:-1],read('offers')*2]:
            with self.assertRaises(ValueError):run(offers=offers)
    def test_rank(self):
        for v,s in [('FIRST','pass'),('SECOND','fail'),('SUBORDINATE','fail'),('SENIOR','refer')]:
            self.assertEqual(item(edit('TP3R',subject='TP4',value=v))['status'],s)
        self.assertEqual(item()['fields']['rank']['reason'],'missing')
    def test_country(self):
        for value,s in [('US','pass'),('CA','pass'),('GB','fail'),('DE','fail'),('ZZ','refer')]:
            self.assertEqual(item(edit('TP4D',value=value))['fields']['country']['state'],s)
        self.assertEqual(item(edit('TP4D',subject='H17'))['fields']['country']['reason'],'missing')
    def test_money(self):
        self.assertEqual([find_state('currency',v) for v in ['CHOICE','OTHER','USD_ONLY','USD']],['fail','fail','pass','refer'])
        for q,expect in [(120,4000000),(130,4000000),(140,F(26000000,7))]:
            usd=min(F(520000000,q),4000000)
            self.assertEqual(usd,expect)
            self.assertEqual(4000000-usd,F(max(0,4000000*q-520000000),q))
        self.assertEqual(F(560000000,144),F(35000000,9))
    def test_term(self):
        for v,s in [('2026-12-04','fail'),('2026-12-05','pass'),('2031-06-30','pass'),('2031-07-01','fail'),('2031-06-31','refer'),('06/07/2031','refer')]:
            self.assertEqual(item(edit('BD2M',value=v),'BD2')['status'],s)
        self.assertEqual(F(86400,4000000),F(216,10000))
    def test_late(self):
        for t,c,s in [('09:59','10:07','pass'),('10:00','10:06','refer'),('10:00','10:07','fail'),('10:07','10:07','fail')]:
            self.assertEqual(item(late('C'),'BD2',event='2026-12-04T'+t,cut='2026-12-04T'+c)['status'],s)
        for s,v in [('refer','WITHDRAWN'),('refer','B+'),('pass','B'),('fail','D')]:
            self.assertEqual(item(late(v),'BD2',cut='2026-12-04T10:07')['status'],s)
    def test_repeat(self):
        rows=read('observations')
        g=next(r for r in rows if r['ref']=='BD2G')
        self.assertEqual(run(rows+[g])['repeats'],['BD2G'])
        self.assertEqual(item(rows+[dict(g,ref='shadow')],'BD2')['status'],'refer')
        with self.assertRaises(ValueError):run(rows+[dict(g,value='C')])
        with self.assertRaises(ValueError):run(edit('TP4D',start='2026-12-05T00:00'))
    def test_time(self):
        for t in ['11:00','09:19','10:0']:
            with self.assertRaises(ValueError):run(event='2026-12-04T'+t,cut='2026-12-04T12:00')
        with self.assertRaises(ValueError):run(cut='2026-12-04T09:59')
    def test_spread(self):
        self.assertEqual((525-350)*400,70000)
        self.assertEqual((210000+105000-280000)*45//360,4375)
        self.assertEqual(F(20,7)+F(15,7),5)

    def test_empty(self):
        r=run([])['results']
        self.assertEqual(len(r),5)
        self.assertEqual(sum(a['state']=='refer' for x in r.values() for a in x['fields'].values()),25)
        self.assertFalse(any(x['survives'] for x in r.values()))
    def test_transfer(self):
        from transfer8 import transfer
        for buyer,mid in [('W8','refer'),('Salt','pass')]:
            for b,full,expected in [(None,False,'refer'),(None,True,mid),('Three',True,'fail'),('Two',True,'pass')]:
                self.assertEqual(transfer('SECOND','B',b,full,buyer=buyer),expected)
            self.assertEqual(transfer('SECOND','B','Two',True,'2031-07-01',buyer),'fail')
            self.assertEqual(transfer('SUBORDINATE','A','One',True,buyer=buyer),'fail')
    def test_economics(self):
        from transfer8 import advantage
        for m,target in [(0,4000),(210000,-2930)]:
            self.assertEqual(advantage(F(33,1000),m),target)
            self.assertEqual(advantage(F(70000,2000000+m),m),0)
            for step in range(1001):
                self.assertEqual(advantage(F(step,1000),m),70000-F(step,1000)*(2000000+m))
    def test_workpaper(self):
        with (root.parent.parent/'evidence/e8-key.csv').open() as f:
            key=list(csv.DictReader(f))
        actual=run()['results']
        self.assertEqual(sorted(actual),sorted(r['facility'] for r in key))
        for r in key:
            a=actual[r['facility']]
            for k in owners:self.assertEqual(a['fields'][k]['state'],r[k])
            self.assertEqual((a['status'],a['remaining'],a['health'],a['survives']),
                             (r['overall'],int(r['cash_left_usd']),int(r['health_usd']),r['individual_survivor']=='yes'))
