import unittest,itertools
from fractions import Fraction as F
from concentration import sheet,read,sale,M
class Concentration(unittest.TestCase):
    def test_borrowers(self):
        both=sheet(buy=['TP3','TP4'])
        self.assertEqual(both['groups']['G17'],9*M)
        self.assertEqual(sum(l[4] for l in both['lines'] if l[2]=='P17'),6*M)
        self.assertEqual(both['room_cents']['G17'],-200*M)
    def test_equal(self):
        self.assertEqual(sheet(buy=['TP3','TP4'],sell=['TP1'])['status'],'pass')
        self.assertEqual(sheet('I9',['TP3','TP4'],['TP1'])['status'],'fail')
    def test_times(self):
        for t,c,s in [(569,569,'pass'),(570,570,'refer'),(570,581,'refer'),(570,582,'fail'),(600,600,'fail')]:
            x=sheet('Q9',['TP4','TP3'],[],t,c)
            self.assertEqual(x['status'],s)
            self.assertEqual(x['loans'],97*M)
            self.assertEqual(x['unresolved'],['TP3'] if s=='refer' else [])
    def test_conflict(self):
        r=read('register')
        a=next(x for x in r if x['borrower']=='H17' and x['start']=='570')
        self.assertEqual(sheet(records=r),sheet(records=r+[a]))
        with self.assertRaises(ValueError):sheet(records=r+[dict(a,group_id='G18')])
        self.assertEqual(sheet(buy=['TP3'],records=r+[dict(a,ref='X')])['status'],'refer')
    def test_lost_register(self):
        r=[x for x in read('register') if x['borrower']!='H17']
        self.assertEqual(sheet(buy=['TP4'],records=r)['status'],'pass')
        self.assertEqual(sheet(buy=['TP4','TP3'],records=r)['status'],'refer')
    def test_rows(self):
        p=read('positions')
        for bad in [p[:-1],p+[p[0]],[dict(p[0],sector='')]+p[1:]]:
            with self.assertRaises(ValueError):sheet(positions=bad)
        for b in [['TP4','TP4'],['TP1'],['I4','TP3','TP4']]:
            with self.assertRaises(ValueError):sheet(buy=b)
        with self.assertRaises(ValueError):sheet('unknown')
        with self.assertRaises(ValueError):sheet(sell=[f'L{i:02}' for i in range(1,23)]+['TP1'])
    def test_new_group(self):
        r=read('register')
        a=sheet('I9',['TP4','I3','H1'],sale,records=r)
        for row in r:
            if row['borrower']=='NI3':row['group_id']='U6'
        b=sheet('I9',['TP4','I3','H1'],sale,records=r)
        self.assertEqual((a['failed'],b['failed'],b['room_cents']['U6']),([],['U6'],-98*M))
    def test_shocks(self):
        for i,d in enumerate([580000,300000,20000,-260000]):
            self.assertEqual(sheet('I9',['TP4'],sale[:i])['room_cents']['G17'],100*d)
        self.assertEqual(sheet('I9',sell=sale)['failed'],['health'])
    def test_complete_grid(self):
        # Independent at ten, in millions, using known groups and direct shares
        for p,h,i,j,u,v,k in itertools.product(*([[0,1]]*6+[range(4)])):
            loans=90+4*p+3*h+4*i+3*j+4*u+v-4*k
            tickets=[t for t,b in zip(['TP4','TP3','I4','I3','H4','H1'],[p,h,i,j,u,v]) if b]
            group=2+4*p+3*h
            health=20+4*u+v
            for rule,den in [('Q9',100),('I9',loans)]:
                if loans>100:
                    with self.assertRaises(ValueError):sheet(rule,tickets,sale[:k])
                    continue
                x=sheet(rule,tickets,sale[:k])
                self.assertEqual((x['groups']['G17'],x['health'],x['base'],x['cash']),(group*M,health*M,den*M,(100-loans)*M))
                self.assertEqual(sum(x['groups'].values()),loans*M)
                expected=F(max(4,group),den)<=F(7,100) and F(health,den)<=F(1,4)
                self.assertEqual(x['status'],'pass' if expected else 'fail')
    def test_continuous(self):
        for i in range(21):
            for j in range(21-i):
                h,n=F(i,2),F(j,2)
                self.assertEqual((20+h)/(82+h+n)<=F(1,4) and 6/(82+h+n)<=F(7,100),
                                 3*h<=2+n and h+n>=F(26,7))
