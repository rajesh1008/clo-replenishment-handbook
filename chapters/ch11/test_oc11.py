from unittest import TestCase
from fractions import Fraction as F
import csv
from oc11 import rows,value,total,tests,flow,run,cure,M,root
from orchard11 import orchard,observation
from oracle11 import pair
class Coverage(TestCase):
    def test_key(self):
        r=run()
        with (root.parent.parent/'evidence/oc11-key.csv').open() as f:
            for line in csv.DictReader(f):
                x=r[line['id']]
                self.assertEqual(x['c'],M*int(line['collateral_m']))
                for k,label in [('S','senior_m'),('M','combined_m')]:
                    self.assertEqual((x['report'][k]['status'],x['report'][k]['covered']),(line[k],int(line[label])*M))
    def test_oracle(self):
        r=run()
        for name,loan,fixture in [('loom','Loom',(10,[6,7],93,90)),('second','Twelve',(12,[8,5],84,80))]:
            for rule,(v,q,ok) in zip('AB',pair(*fixture)):
                x=r[name+'-'+rule]
                self.assertEqual(x['trace'][loan]['counted'],v*M)
                self.assertEqual((F(x['report']['M']['ratio']),x['report']['M']['status']=='pass'),(q,ok))
    def test_errors(self):
        a=rows('loom')
        for bad in (a[1:],a+[a[-1]]):
            with self.assertRaisesRegex(ValueError,'inventory'):total('loom','A',bad)
        for k,v in [('discount',''),('flags','default+default'),('flags','other'),('default','10000001')]:
            with self.assertRaises(ValueError):total('loom','A',[a[0],dict(a[1],**{k:v}),a[2]])
        with self.assertRaises(ValueError):total('loom','C')
        with self.assertRaises(ValueError):cure(1,1,1,1,0)
        with self.assertRaises(ValueError):tests(1,None,2)
    def test_same_symptom(self):
        a=rows('loom')
        a[-1]['restricted']='3000000'
        x,l=total('loom','A',a)
        y,r=total('loom','B')
        self.assertEqual((x,y,l['Loom']['counted'],r['Loom']['counted']),(96*M,96*M,6*M,3*M))
    def test_overlap(self):
        self.assertEqual(value(10,dict(d=6,q=6),'A'),(6,['d','q']))
        self.assertEqual(value(10,dict(d=2,q=3),'B')[0],0)
        self.assertEqual(value(10,dict(d=6,q=0),'A')[0],0)
    def test_boundary(self):
        for delta in [-1,0,1]:
            r=tests(99*M+delta,80*M,10*M)['M']
            self.assertEqual((r['status']=='pass',r['margin_cents']),(delta>=0,delta*100))
        self.assertEqual(tests(97*M,0,10*M)['S'],{'status':'retired'})
        self.assertEqual(tests(97*M,80*M,0)['M'],{'status':'retired'})
    def test_full(self):
        for c,equity,after in [(105,3,80),(97,0,77),(99,3,80),(96,0,77)]:
            x=flow(c*M)
            self.assertEqual(sum(t[1] for t in x['journal']),4600000)
            self.assertEqual((x['decision']['equity'],x['senior_after']),(equity*M,after*M))
        self.assertEqual(flow(96*M,interest=3600000)['closing']['M']['margin_cents'],-80000000)
        with self.assertRaises(ValueError):flow(97*M,interest=1599999)
    def test_smallest(self):
        x=flow(97*M,'C11')
        self.assertEqual(x['decision']['payment'],1818182)
        self.assertEqual(x['closing']['M']['margin_cents'],20)
        self.assertEqual(x['decision']['previous']['M']['margin_cents'],-90)
        self.assertEqual(cure(97*M,80*M,10*M,1850000,100000)['held'],50000)
        self.assertEqual(cure(98*M,80*M,10*M,3*M)['equity'],2090909)
    def test_orchard(self):
        for p in range(101):
            expected=(86+4)*M+(5500000+min(70,p)*50000 if p<=75 else 8000000 if p<=90 else 7900000)
            r=orchard(p)
            self.assertEqual(r['total'],expected)
            self.assertEqual(r,orchard(p,order=['E3','E2','E1']))
            self.assertEqual(sum(v['assigned'] for v in r['lines'].values()),7*M)
        self.assertEqual(orchard(80,discount=100)['total'],99300000)
        self.assertEqual(orchard(80,allowance=15*M)['total'],99500000)
    def test_cuts(self):
        self.assertEqual(observation(1200,'correction')['ref'],'V1')
        self.assertEqual(observation(1210,'correction')['report']['total'],98*M)
        self.assertEqual(observation(1210,'new')['report']['total'],99*M)
        self.assertEqual(observation(1210,'conflict')['status'],'refer')
    def test_stone(self):
        self.assertEqual([r[0] for r in pair(8,[6,7],63,60)],[6,5])
        self.assertEqual(68*M*100-115*59*M,15*M)
        self.assertEqual(67*M*100-115*59*M,-85*M)
        self.assertEqual([115*x-100*M for x in (869565,869566)],[-25,90])
    def test_bank(self):
        for assets,delta in [(78,500000),(82,0)]:
            self.assertEqual((3+min(77,assets)-min(80,assets))*M//4,delta)
