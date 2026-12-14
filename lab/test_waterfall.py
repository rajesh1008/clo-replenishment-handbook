import unittest
from waterfall import allocate,review
from itertools import product

class TestPayment(unittest.TestCase):
    def test_schedules(self):
        self.assertEqual([80000*8*90//36000,10000*16*90//36000],[1600,400])
        for result,close in [('fail',76100),('pass',77000)]:
            rows=allocate(result)
            self.assertEqual(rows[-1][4:],[0,2000,close])
            self.assertEqual(sum(r[3] for r in rows),6000)
            self.assertTrue(review(rows,result))

    def test_balanced_wrong_recipient(self):
        with self.assertRaisesRegex(ValueError,'entitlement'):
            review(allocate('pass'),'fail')

    def test_register_error(self):
        rows=allocate('fail')
        rows[-1][-1]=77000
        with self.assertRaisesRegex(ValueError,'register'):
            review(rows,'fail')

    def test_unresolved(self):
        for x in (None,False,'unconfirmed'):
            with self.assertRaises(ValueError):allocate(x)
        for x in (0,90,1699,1850,2099,True,-10,2100.0):
            with self.assertRaises(ValueError):allocate('pass',x)

    def test_limit(self):
        self.assertEqual(allocate('fail',3000,5000,2400)[-1][3:],[1500,0,3500,0])
        self.assertEqual(allocate('fail',3000,5000,600)[-1][3:],[0,300,5000,0])

    def test_grid(self):
        for args in product(('pass','fail'),[2100,2101,3000,102100],[0,2999,3000,3001,5000],
                            [0,600,900,901,2400,3900,80000]):
            rows=allocate(*args)
            self.assertTrue(review(rows,*args))
            self.assertEqual(sum(r[3] for r in rows)+sum(rows[-1][4:6]),sum(args[1:3]))
            self.assertTrue(all(min(r[3:])>=0 for r in rows))
            self.assertEqual(sum(r[3] for r in rows if r[2]=='senior principal'),args[3]-rows[-1][-1])

