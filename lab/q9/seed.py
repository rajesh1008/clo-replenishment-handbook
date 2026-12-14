from pathlib import Path
import csv
root=Path(__file__).parent
with (root/'positions.csv').open('w') as p,(root/'register.csv').open('w') as r:
    a,b=csv.writer(p),csv.writer(r)
    a.writerow(['facility','borrower','sector','usd','kind','source'])
    b.writerow(['ref','borrower','group_id','start','end','received'])
    def add(f,k,h,n,t='open'):
        a.writerow([f,k,h,n*1000000,t,'F-'+f])
    def reg(k,g,start=0,end=1440,received=0):
        b.writerow(['R-'+k+'-'+str(start),k,g,start,end,received])
    for i in range(1,23):
        k=f'B{i:02}'
        add(f'L{i:02}',k,'health' if i<=5 else 'other',4)
        reg(k,'U'+str(i))
    reg('P17','G17')
    reg('H17','G18',0,570)
    reg('H17','G17',570,1440,582)
    add('TP1','P17','other',2)
    add('TP4','P17','other',4,'offer')
    add('TP3','H17','other',3,'offer')
    for f,v,h in [('I4',4,'other'),('I3',3,'other'),('H4',4,'health'),('H1',1,'health')]:
        add(f,'N'+f,h,v,'offer')
        reg('N'+f,'V'+f)
