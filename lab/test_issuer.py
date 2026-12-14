import unittest
from issuer import *
class Issuer(unittest.TestCase):
    def test_terminal_crosscheck(self):
        for s in range(81):
            for loss in range(s+21):
                x=capital(s+20,s,10,s+20-loss)
                self.assertEqual((x['senior_short'],x['middle_short'],x['residual']),
                    (max(loss-20,0),max(0,min(10,loss-10)),max(10-loss,0)))
    def test_different_histories(self):
        self.assertEqual([capital(90,s,10,75)['senior_short'] for s in (70,80)],[0,5])
        self.assertEqual(32-(4+F(2,5)*67),F(6,5))
    def test_register(self):
        a=custody(dict(P=32,R=20,A=16,E=12),10,80)
        b=custody(dict(P=24,R=28,A=16,E=12),10,80)
        self.assertEqual((sum(a.values()),sum(b.values()),a['P']-b['P']),(10,10,1))
        with self.assertRaises(ValueError):custody(dict(P=32,R=20,A=16,E=11),10,80)
    def test_servicing(self):
        k=('Slate','FG6','S884')
        record=(k,800000,32000)
        self.assertEqual(fen({},6400000,[record,record]),(5600000,832000))
        self.assertEqual(fen({k:record[1:]},5600000,[record]),(5600000,832000))
        with self.assertRaises(ValueError):fen({},6400000,[record,(k,799999,32001)])
        self.assertEqual(bill(6400000)-bill(5600000),Decimal('1333.34'))
        self.assertEqual(bill(800000),Decimal('1333.33'))
    def test_perimeter(self):
        a=accounts()
        self.assertEqual(list(map(sum,a.values())),[170,1002,1002,1002,1002,662])
        self.assertEqual(sum(a['P19 debit'][:3]),702)
        self.assertEqual(a['out'],(650,12,0,0))
    def test_quotes(self):
        self.assertEqual(sterling(7,F(4,3),'USD/GBP'),sterling(7,'0.75','GBP/USD'))
        self.assertEqual(sterling(9,'0.75','GBP/USD')+F('.78'),F('7.53'))
        self.assertEqual(F('7.53')-F('0.78')-F('6.7')*F('0.75'),F('1.725'))
        with self.assertRaises(ValueError):sterling(7,0,'GBP/USD')
    def test_harbour(self):
        for x in range(95):
            overlay=len(set(range(x,x+6)) & set(range(10,20)))
            self.assertEqual(harbour(x)[2],4+F(overlay,5))
    def test_bell(self):
        p=bell_input()
        a=bell(p)
        self.assertEqual((a['paid'],a['loss'],a['available_before_loss']),(F(15,8),F(9,8),66))
        p['priority'].reverse()
        self.assertEqual(bell(p)['loss'],0)
        p['summary']='52.5'
        with self.assertRaises(ValueError):bell(p)
    def test_break_even(self):
        self.assertEqual(F(7,8)*10+F(1,8)*6,F('9.5'))
        self.assertEqual(collect(785,800,100,100),(785,0,0))
        self.assertEqual(collect(820,800,100,100),(800,20,0))
