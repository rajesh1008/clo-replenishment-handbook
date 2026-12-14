"""Regenerate teaching slips deterministically."""
from pathlib import Path
import csv
root=Path(__file__).parent
with (root/'observations.csv').open('w',newline='') as f:
 w=csv.writer(f)
 w.writerow('ref field subject owner value start stop known'.split())
 def slip(ref,k,s,o,v,end='2026-12-05T00:00'):
    w.writerow([ref,k,s,o,v,'2026-12-01T00:00',end,'2026-12-03T17:00'])
 with (root/'offers.csv').open() as src:
    for row in csv.DictReader(src):
        i=row['facility']
        if i!='TP4':slip(i+'R','rank',i,'credit','FIRST')
        slip(i+'D','country',row['borrower'],'registry','CA' if i=='TP4' else 'US')
        slip(i+'C','currency',i,'terms','CHOICE' if i=='FC6' else 'USD_ONLY')
        slip(i+'M','maturity',i,'terms','2031-06-30')
        if i!='FC6':slip(i+'G','grade',i,'Compass-C1','B','2026-12-04T10:00' if i=='RM5' else '2026-12-05T00:00')
 slip('TP3R','rank','TP3','credit','FIRST')
 slip('TP4N','rank','TP4','dealer','FIRST')
 slip('RM5N','grade','RM5','dealer','A')
