import unittest, sqlite3
from review import seed,run,interest,sector,coverage,M,CUT
from fractions import Fraction as F

class Review(unittest.TestCase):
    def setUp(self): self.db=seed()
    def tearDown(self): self.db.close()
    def amend(self,sql): self.db.execute(sql)
    def test_original(self):
        for ids,state,h,cash in [((),'KEEP_CASH',20,10),(('H10',),'REJECT',30,0),(('I10',),'DRAFT_ONLY',20,0)]:
            r=run(self.db,ids)
            self.assertEqual((r['state'],r['position']['after'],r['position']['cash_left'],r['accounts']['interest_held'],r['authorised']),(state,h*M,cash*M,50000,False))
    def test_combination(self):
        for x in ['A','B']: self.assertEqual(run(self.db,[x])['state'],'DRAFT_ONLY')
        self.assertEqual(run(self.db,['A','B'])['reasons'],['SECTOR'])
        self.assertEqual(run(self.db,['C'])['state'],'REFER')
    def test_denominator(self):
        for x,a,b in [(0,F(1,5),F(2,9)),(5,F(1,4),F(5,19)),(10,F(3,10),F(3,10))]:
            self.assertEqual((sector(20,90,x,10,True),sector(20,90,x,10,False)),(a,b))
        with self.assertRaises(ValueError):sector(0,0,0,0,False)
    def test_headroom_property(self):
        for h in range(0,91):
            for x in range(11):
                self.assertEqual(sector(h,90,x,10,True)<=F(1,4),x<=25-h)
                self.assertEqual(sector(h,90,x,10,False)<=F(1,4),3*x<=90-4*h)
    def test_changed_price(self):
        self.amend("UPDATE quote SET cost=10020000 WHERE facility_id='I10'")
        self.assertEqual(run(self.db,['I10'])['reasons'],['FUNDING'])
    def test_wrong_split_balances(self):
        self.amend("UPDATE allocation SET usd=CASE bucket WHEN 'interest' THEN 0 ELSE 10050000 END")
        self.assertEqual(run(self.db)['reasons'],['ALLOCATION'])
    def test_missing_child(self):
        self.amend("DELETE FROM allocation")
        self.assertEqual(run(self.db)['reasons'],['ALLOCATION'])
    def test_late(self):
        self.amend("UPDATE wire SET known_at='2026-06-12T11:20:00'")
        self.assertEqual(run(self.db,['I10'])['reasons'],['UNCONFIRMED_RECEIPT'])
        self.assertEqual(run(self.db,['I10'],'2026-06-12T11:20:00')['reasons'],['REQUOTE'])
    def test_duplicate(self):
        with self.assertRaises(sqlite3.IntegrityError): self.amend('INSERT INTO wire SELECT * FROM wire')
        self.assertEqual(run(self.db,['A','A'])['reasons'],['DUPLICATE'])
    def test_stale(self):
        self.assertEqual(run(self.db,['H10'],requested='A1')['state'],'HOLD')
        self.amend("UPDATE terms SET cap_bp=3000")
        self.assertEqual(run(self.db,['H10'])['state'],'HOLD')
    def test_expiry(self):
        self.assertEqual(run(self.db,['I10'],'2026-06-12T11:00:00')['reasons'],['REQUOTE'])
    def test_forward_rating(self):
        self.amend("UPDATE quote SET rating_received='2026-06-12T10:16:00'")
        self.assertEqual(run(self.db,['A'])['state'],'REFER')
    def test_replay(self):
        a=run(self.db,['B','A'])
        self.assertEqual(a,run(self.db,['A','B']))
        self.assertEqual(self.db.execute('SELECT count(*) FROM review').fetchone()[0],1)
    def test_coupon(self):
        self.assertEqual(interest(10*M,200,300,300,'2026-05-13','2026-06-12'),5000000)
        self.assertEqual(interest(1,0,0,18000,'2026-06-01','2026-06-02'),1)
        self.assertEqual(interest(1,0,0,17999,'2026-06-01','2026-06-02'),0)
    def test_slices(self):
        a=interest(4*M,300,300,300,'2026-05-13','2026-05-25')
        for rate,expected in [(300,14000),(600,17000)]:
            b=interest(2*M,rate,300,300,'2026-05-25','2026-06-12')
            self.assertEqual(a+b,expected*100)
    def test_coverage_two_inputs(self):
        for p,vals,rest,debt in [(10,[6,7],93,90),(12,[3,6],96,90)]:
            for key,adj in [('A',min(vals)),('B',max(0,p-sum(p-v for v in vals)))]:
                self.assertEqual(coverage(p,vals,rest,debt,key),(adj,F(rest+adj,debt)>=F(11,10)))
        with self.assertRaises(ValueError):coverage(10,[11],90,90,'A')
if __name__=='__main__': unittest.main()
