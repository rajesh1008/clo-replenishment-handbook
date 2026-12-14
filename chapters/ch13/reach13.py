from fractions import Fraction as F
def reach(c,work=9):
    if c not in ('hold','H','L') or type(work)!=int or not 0<=work<=30:raise ValueError('review')
    # face in millions, margin, years, score and assessed proceeds
    n,m,t,g,p={'hold':(0,0,0,0,0),'H':(10,700,7,900,3),'L':(10,400,3,400,5)}[c]
    weights=(50+n,60+n+(10-n),60+n,90+n)
    masses=(50*350+n*m,20+30*3+10*2+n*t,6000+n*g,(30+5+work+p)*100)
    s,y,a,r=[F(x,d) for x,d in zip(masses,weights)]
    return weights,[s,y,a,r],[s>=355,y<=3,a<=270,r>=49]
if __name__=='__main__':
    for c in ('hold','H','L'):print(c,reach(c))
    print('Willow',F(40*2+10*6,60),F(40*2+10*6,50),F(40*2+5*2+5*6,50))
