import unittest,json
from itertools import product
from clauses import packet,screen,search,window,walk
class TestClause(unittest.TestCase):
    def setUp(self):self.d=packet()
    def test_inventory(self):
        self.assertEqual(search(self.d), (list('BSFRN'),list('BSRN'),list('BS')))
        for k in ['B','S','BS.review','BS.json','inventory.json']:
            d=self.d.copy()
            del d[k]
            self.assertEqual(screen(d)['status'],'refer')
    def test_stale(self):
        self.assertEqual(screen(self.d,chain='B')['reason'],'wrong chain')
        self.assertEqual(screen(dict(self.d,S=self.d['S'].splitlines()[0]))['reason'],'undefined D')
        for k,v in [('BS.review','B.review'),('S','F'),('B','F'),('BS.json','B.json')]:
            self.assertEqual(screen({**self.d,k:self.d[v]})['status'],'refer')
        self.assertEqual(screen(self.d,deal='SR8')['status'],'refer')
    def test_edges(self):
        for t,expected in [('09:14','missing S'),('09:15','await review'),('09:39','await review'),('09:40','M')]:
            self.assertEqual(screen(self.d,cut='2026-12-01T'+t)['reason'],expected)
        for event,val in [('10-31T23:59','fail'),('11-01T00:00','pass'),('11-04T23:59','pass'),('11-05T00:00','fail'),('12-09T23:59','pass'),('12-10T00:00','fail')]:
            self.assertEqual(screen(self.d,event='2026-'+event,launch=True,face=3900000 if event<'12' else 4100000,clean=4000000)['status'],val)
        for t,usd in [('11-30T23:59',4100000),('12-01T00:00',3936000)]:
            r=screen(self.d,event='2026-'+t)
            self.assertEqual((r['usd'],r['mode']),(usd,'replay'))
    def test_register(self):
        for name in ['B','BS']:
            obj=json.loads(self.d[name+'.json'])
            walk(obj['graph'])
            for k in ['T','A','H','M','D','X']:
                file,line=obj['spans'][k]
                self.assertEqual(self.d[file].decode().splitlines()[line-1].split('|')[0],k)
        for v in ['screen','unknown']:
            with self.assertRaises(ValueError):walk({'screen':[v]})
        bad=json.loads(self.d['BS.json'])
        bad['minimum_usd']=3900000
        self.assertEqual(screen(dict(self.d,**{'BS.json':json.dumps(bad).encode()}))['reason'],'mapping')
    def test_grid(self):
        # Independent sets of allowed amounts and days. Replay at a common later cut.
        amounts=[3999999,4000000,4000001]
        for day,face,cost,a,h,x in product(['11-04','11-05','12-01'],amounts,amounts,*([[False,True]]*3)):
            enough=face in amounts[1:] and (day!='12-01' or cost in amounts[1:])
            accept=a and not h and (enough or (x and day=='11-04'))
            r=screen(self.d,'2026-'+day+'T00:00',face=face,clean=cost,written=a,suspended=h,launch=x)
            self.assertEqual(r['status'],'pass' if accept else 'fail')
    def test_scope(self):
        for k in ['written','suspended','face','clean']:
            for v in [None,0,'1',-1,1.5]:
                self.assertEqual(screen(self.d,**{k:v})['status'],'refer')
        self.assertEqual(screen(self.d,event='2026-11-03T10:00')['reason'],'X')
        self.assertEqual(screen(self.d,event='2026-11-06T10:00',clean=None)['status'],'pass')
        self.assertEqual(screen(self.d,event='2026-11-03T10:00',launch=True,face=None)['reason'],'X')
        self.assertEqual(screen(self.d,event='2026-11-31T10:00')['status'],'refer')
    def test_window(self):
        for c,s,b,w,a in product(['amber','blue'],['ordinary','rescue'],*([range(93,103)]*3)):
            ok=a>=100 or (c=='amber' and a>=(b if s=='ordinary' else w))
            self.assertEqual(window('2026-12-10T23:59',c,s,b,w,a),'pass' if ok else 'fail')
        for t,val in [('07T23:59','fail'),('08T00:00','pass'),('10T23:59','pass'),('11T00:00','fail')]:
            self.assertEqual(window('2026-12-'+t,'amber','rescue',98,94,96),val)
    def test_transfer(self):
        self.assertEqual(41*98000+41*250+2000,4030250)
        # Changed treatment in the assessment. Dollar values are independently locked.
        self.assertEqual((39*100000,39*96000+39*250+2000),(3900000,3755750))

    def test_mandates(self):
        tickets=range(1,51)
        debits={n:96000*n+250*n+2000 for n in tickets}
        self.assertEqual([debits[i] for i in [41,42,43]],[3948250,4044500,4140750])
        for floor,n in [(6000000,41),(5900000,42)]:
            self.assertEqual(max(i for i in tickets if 10000000-debits[i]>=floor),n)
        self.assertEqual([n for n in tickets if debits[n]<=4000000 and screen(self.d,face=n*100000,clean=n*96000)['status']=='pass'],[])
    def test_eastgate(self):
        def residual(n,fee):return 5000000-1000-n*(80000*98//100+fee)
        self.assertEqual([residual(38,200),residual(39,200),residual(39,1200)],[2012200,1933600,1894600])
    def test_diagnostics(self):
        self.assertEqual(screen(self.d,cut='2026-12-01T09:30',event='2026-12-01T09:30')['reason'],'await review')
        self.assertEqual(screen(self.d,cut='2026-12-01T09:40',event='2026-12-01T09:30')['mode'],'replay')
        self.assertEqual(screen(self.d,cut='2026-12-01T09:40',event='2026-12-01T09:30',chain='B')['reason'],'wrong chain')
        self.assertEqual(screen(self.d,event='2026-11-04T23:59',launch=True,written=False)['reason'],'A')
        self.assertEqual(screen(self.d,event='2026-11-04T23:59',launch=True,suspended=True)['reason'],'H')
