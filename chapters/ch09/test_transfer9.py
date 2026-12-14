from unittest import TestCase
from fractions import Fraction as F
from audit9 import audit
class Review(TestCase):
    def test_grid_summary(self):
        states,err=audit()
        self.assertEqual(dict(states),{'pass/pass':97,'pass/fail':76,'fail/fail':44,'funding':39})
        self.assertEqual(dict(err),{'I9':31,'Q9':44})
    def test_fen(self):
        for a,b,s,base in [(0,0,0,45),(2,0,0,46),(0,2,0,46),(2,2,0,47),(2,2,3,F(91,2)),(2,2,2,46)]:
            self.assertEqual(40+a+b-s+F(10-a-b+s,2),base)
            self.assertTrue(max(3,2+a,b)*10<=base and 8*5<=base)
            self.assertEqual(10*(2+a+b)>base,a+b==4)
    def test_notes(self):
        # thousands of currency units
        for recover,other,expected in [(60,0,[0,160]),(60,1000,[320,960]),(30,0,[960,640])]:
            losses=[60*(100-recover),20*(100-recover)+2400]
            self.assertEqual([min(8000,max(0,v+other-3000))*F(4,5) for v in losses],expected)
        for rec,net in [(60,100),(80,0)]:
            loss=40*(100-rec)
            self.assertEqual(loss-min(1500,loss),net)
    def test_rounding(self):
        self.assertEqual(round(F(604,86),1),7)
        self.assertEqual(F(7,100)*86000000-6040000,-20000)
        self.assertEqual(F(7,100)*85710000-6000000,-300)
    def test_hand_key(self):
        import csv
        from concentration import sheet,sale,root,M
        with (root.parent.parent/'evidence/q9-key.csv').open() as f:
            for r in csv.DictReader(f):
                x=sheet(r['rule'],r['buy'].split('+') if r['buy'] else [],sale[:int(r['sale_count'])],int(r['at']),int(r['cut']))
                self.assertEqual([x['loans'],x['cash'],x['base'],x['groups']['G17'],x['loans']-sum(x['groups'].values()),x['health']],
                                 [M*int(r[k+'_m']) for k in ['loans','cash','base','confirmed_G17','unassigned','health']])
                self.assertEqual(r['status'],x['status'])
