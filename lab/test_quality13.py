from quality13 import *
import unittest
class Quality(unittest.TestCase):
    def test_key(self):
        with (Path(__file__).resolve().parents[1]/'evidence/q13-key.csv').open() as f:
            for row in list(csv.reader(f))[1:]:
                d=assess(load(),row[0])
                self.assertEqual(d['weights']+d['mass'],list(map(int,row[1:-1])))
                self.assertEqual(','.join(d['rejection']),row[-1])
    def test_reference(self):
        for c,lim in [('hold',212),('L',216)]:
            self.assertFalse(assess(load(),c,lim)['rejection'])
            self.assertEqual(assess(load(),c,lim+1)['rejection'],['spread'])
        self.assertEqual(assess(load(),ref=0)['averages'][0],'1025/2')
        self.assertEqual(assess(load(),ref=250)['averages'],assess(load(),ref=300)['averages'])
    def test_missing(self):
        data=load()
        data[0][-1]['grade']=''
        with self.assertRaisesRegex(ValueError,'grade'):assess(data,'L')
        self.assertEqual(assess(data,'H')['rejection'],['life'])
    def test_status(self):
        data=load()
        data[0][1]['status']='default'
        d=assess(data)
        self.assertEqual(d['averages'],['350','13/6','100','175/3'])
        self.assertEqual(d['workout'],30)
        data[0][1]['status']='unknown'
        with self.assertRaises(ValueError):assess(data)
    def test_inventory(self):
        a,b=load()
        for x,y in [(a+a[:1],b),(a[1:],b),(a,b+b[:1]),(a,b[1:]),(a,b+[dict(id='Z')])]:
            with self.assertRaises(ValueError):assess((x,y))
    def test_order(self):
        a,b=load()
        self.assertEqual(assess((a[::-1],b[::-1])),assess((a,b)))
    def test_units(self):
        for k,v in [('recovery','0.60'),('recovery','6000'),('floor',''),('face','-1'),('kind','fixed')]:
            d=load()
            d[0][0][k]=v
            with self.assertRaises(ValueError):assess(d)
        for ref in [-1,True,2.0]:
            with self.assertRaises(ValueError):assess(load(),ref=ref)
    def test_date(self):
        for v in ['2027-03-22','2029-03-21','missing']:
            d=load()
            d[1][0]['date']=v
            with self.assertRaises(ValueError):assess(d)
    def test_misleading(self):
        d=load()
        d[1][4]['date']='2032-03-22'
        self.assertFalse(assess(d,'H')['rejection'])
        self.assertEqual(assess(load(),'H')['slack'],[3800,-20,0,0])
    def test_revision(self):
        d=load()
        d[0][2]['grade']='Clay'
        self.assertEqual(assess(d,'H')['rejection'],['life','grade'])
    def test_empty(self):
        d=load()
        for item in d[0][:2]:item['status']='default'
        with self.assertRaisesRegex(ValueError,'population'):assess(d)
    def test_loss(self):
        self.assertEqual(sum(F(p*q*(100-r),10000) for p,q,r in [(50,1,60),(30,4,40),(10,2,50)]),F(102,100))
class Transfer(unittest.TestCase):
    def test_reach(self):
        from reach13 import reach
        self.assertEqual(reach('hold')[0],(50,70,60,90))
        self.assertEqual(reach('hold')[2],[False,True,True,False])
        self.assertEqual(reach('H')[2],[True,True,True,False])
        self.assertTrue(all(reach('L')[2]))
        self.assertFalse(all(reach('L',8)[2]))
        with self.assertRaises(ValueError):reach('L',None)
    def test_bridge(self):
        d=load()
        d[0][1]['status']='default'
        self.assertEqual(assess(d,'H')['averages'][1::2],['20/7','380/7'])
class Repair(unittest.TestCase):
    def test_schedule(self):
        from repair13 import review
        a,b=load()
        self.assertEqual(review((a,b[::-1]),'H','Q13-v1')['state'],'reject')
        with self.assertRaises(ValueError):review((a,b),'H','Q13-old')
        b[4]['date']='2032-03-22'
        self.assertEqual(review((a,b),'H','Q13-v1')['missing'],[('H','2034-03-22','10')])
        self.assertEqual(review((a,b),'L','Q13-v1')['state'],'further review')
        self.assertEqual(review((a,b+b[:1]),'hold','Q13-v1')['state'],'refer schedule')
    def test_memo(self):
        d=load()
        d[0][3]['margin']='650'
        d[1][4]['date']='2033-03-22'
        r=assess(d,'H')
        self.assertEqual(r['rejection'],['life'])
        self.assertEqual(r['averages'][1],'31/10')
    def test_willow(self):
        self.assertEqual(F(40*360+10*600,50),408)
        self.assertEqual(F(40*100+10*900,50),260)
        self.assertEqual([w+24+4>=30 for w in [3,1,2]],[True,False,True])
