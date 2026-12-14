import unittest,sqlite3
from repair import base,at,check,credit,message,steps,SQL,transfer,P,I
from cure import trace,deadline,due,late,initial,monday,scenarios
class Events(unittest.TestCase):
    def setUp(self): self.db=base()
    def tearDown(self): self.db.close()
    def test_visibility(self):
        for t in [at(10,15),at(10,40),at(10,45,59)]:
            self.assertEqual(check(self.db,t)['by_account'],{})
        self.assertEqual(check(self.db,at(10,46))['by_account']['NQ']['principal'],400000000)
        self.assertEqual(check(self.db,at(10,42),at(10,46))['by_account']['NQ']['interest'],2000000)
        self.assertFalse(check(self.db,at(10,15),at(10,46))['by_account'])
    def test_four_cases(self):
        for (_,r),(faulty,usable,held) in zip(steps(),[(8,4,0),(8,4,402000000),(12,8,0),(16,4,402000000)],strict=True):
            a=r['by_account']['NQ']
            self.assertEqual((r['wrong_join_principal'],a['principal'],a['held_gross']),(faulty*10**8,usable*10**8,held))
    def test_missing_left(self):
        credit(self.db,'D42')
        with self.assertRaisesRegex(ValueError,'population'):check(self.db,at(10,47),sql=SQL.replace('LEFT JOIN','JOIN'))
    def test_copied_advice(self):
        for i in range(1,51):
            message(self.db,'copy'+str(i),'D41')
            r=check(self.db,at(10,47))
            self.assertEqual((r['credits'][0]['copies'],r['by_account']['NQ']['principal']),(2+i,P))
    def test_unmatched(self):
        message(self.db,'orphan','D98')
        self.assertEqual(check(self.db,at(10,47))['unmatched_messages'],['orphan'])
    def test_bad_split(self):
        credit(self.db,'D42',gross=P+I+1)
        message(self.db,'M3','D42')
        self.assertEqual(check(self.db,at(10,47))['credits'][1]['disposition'],'MISMATCH')
    def test_unique(self):
        with self.assertRaises(sqlite3.IntegrityError):credit(self.db,'D41')
    def test_transfer(self):
        a,b,c=transfer()
        self.assertEqual(a['unmatched_messages'],['E-3'])
        self.assertEqual(a['by_account']['East']['principal'],120000000)
        self.assertEqual(a['by_account']['West']['principal'],80000000)
        self.assertEqual(b['by_account'],c['by_account'])
        self.assertEqual(c['by_account']['East']['principal'],150000000)
    def test_boundary(self):
        self.assertFalse(trace(initial,deadline)['default_occurred'])
        for name,r in scenarios().items():
            self.assertEqual(r['default_occurred'],name!='timely')
            self.assertEqual(r['cash']['recovery'],int(name=='late'))
            self.assertEqual(r['open_claim']['principal'],int(name=='no_cent'))
            self.assertEqual(r['cash']['principal'],1000000000-int(name!='timely'))
    def test_interest_first(self):
        for amount in [1,4999999,5000000,5000001,205000000,1005000000,1005000001]:
            s=trace([(monday,'x',amount)],monday)
            self.assertEqual(s['cash']['principal'],min(1000000000,max(0,amount-5000000)))
            self.assertEqual(s['cash']['unresolved'],int(amount>1005000000))
    def test_order(self):
        self.assertEqual(trace(initial,monday,'principal')['cash']['principal'],205000000)
        self.assertEqual(trace(initial,deadline,'principal')['open_claim'],dict(principal=0,interest=1))
    def test_unsupported(self):
        with self.assertRaises(ValueError):trace([(late,'L',500)],late)
        with self.assertRaises(ValueError):trace(initial*2,late)
        with self.assertRaises(ValueError):trace([(due,'x',0.01)],late)
if __name__=='__main__':unittest.main()
