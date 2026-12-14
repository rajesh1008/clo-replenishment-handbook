import unittest
from holders import custody,funding,bridge
from fractions import Fraction as F

class Holders(unittest.TestCase):
    def test_split(self):
        for n in range(51):
            c=custody(n)
            self.assertEqual([v['total'] for v in c.values()],[310-n,260,80+n])
            for p in range(251):
                c=custody(n,p,0)
                self.assertEqual(sum(v['total'] for v in c.values()),p)
                self.assertEqual(sum(v['old_due'] for v in c.values()),250-p)
                self.assertEqual(sum(v['new_due'] for v in c.values()),400)
        self.assertEqual(custody(30,180,0)['Moss']['old_due'],F('8.4'))
    def test_invalid(self):
        for args in [(51,),(-1,),(0,180,1),(0,251,0)]:
            with self.assertRaises(ValueError):custody(*args)
    def test_protection(self):
        for rule,delta in [('R',0),('T',250)]:
            for s in ('waiting','delayed','paid'):
                self.assertEqual(funding(rule,s)['margin'],-70-delta)
            self.assertEqual(funding(rule,'cancelled')['margin'],50-delta)
        for p in [1949,1950,1951]:
            self.assertEqual(funding('R','cancelled',p)['margin'],1950-p)
        with self.assertRaises(ValueError):funding('R','released')
    def test_match(self):
        receipt=('P120','NQ1',120,'final')
        self.assertEqual(bridge(2000,False,receipt),1830)
        self.assertEqual(bridge(1880,True,receipt),1830)
        with self.assertRaises(ValueError):bridge(2000,False,('P121','NQ1',120,'final'))
