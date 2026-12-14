"""Assessor exercise. Local row tie to a separately stipulated approved schedule."""
from quality13 import assess,load
from collections import Counter
SIGNED=(('A','2028-03-22','20'),('A','2030-03-22','30'),('B','2031-03-22','30'),
        ('C','2029-03-22','10'),('H','2034-03-22','10'),('L','2030-03-22','10'))
def review(rows,choice,version):
    if choice not in ('H','L','hold') or version!='Q13-v1':raise ValueError('terms')
    scope=set('ABC')|({choice} if choice!='hold' else set())
    signed=Counter(x for x in SIGNED if x[0] in scope)
    given=Counter((p['id'],p['date'],p['amount']) for p in rows[1] if p['id'] in scope)
    if given!=signed:
        return dict(state='refer schedule',missing=sorted((signed-given).elements()),unapproved=sorted((given-signed).elements()))
    res=assess(rows,choice)
    return dict(state='reject' if res['rejection'] else 'further review',reason=res['rejection'])
def run():
    a,b=load()
    print('original',review((a,b),'H','Q13-v1'))
    b[4]['date']='2032-03-22'
    print('forecast arithmetic only',assess((a,b),'H')['rejection'])
    print('forecast with schedule control',review((a,b),'H','Q13-v1'))
    print('other proposal',review((a,b),'L','Q13-v1'))
    a,b=load()
    print('joined face',sum(int(x['face']) for x in a[:3] for p in b if p['id']==x['id']))
    print('distinct face',sum(int(x['face']) for x in a[:3]))
if __name__=='__main__':run()
