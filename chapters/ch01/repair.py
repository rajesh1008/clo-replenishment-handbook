"""Exercise for 12 June 2026. UTC seconds since midnight. USD cents."""
from pathlib import Path
import sqlite3
import json
SQL=Path(__file__).with_suffix('.sql').read_text()
P,I=400000000,2000000
def at(hour,minute,second=0):
    return 3600*hour+60*minute+second
def start():
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.executescript("""
    CREATE TABLE bank(account TEXT NOT NULL,ref TEXT NOT NULL,
        gross INTEGER NOT NULL CHECK(gross>0),p INTEGER NOT NULL CHECK(p>=0),
        i INTEGER NOT NULL CHECK(i>=0),posted INTEGER NOT NULL,
        seen INTEGER NOT NULL CHECK(seen>=posted), PRIMARY KEY(account,ref)) STRICT;
    CREATE TABLE advice(id TEXT PRIMARY KEY,account TEXT NOT NULL,ref TEXT NOT NULL,
        p INTEGER NOT NULL CHECK(p>=0),i INTEGER NOT NULL CHECK(i>=0),seen INTEGER NOT NULL) STRICT;
    """)
    return db
def credit(db,ref,acc='NQ',p=P,i=I,posted=at(10,40),seen=at(10,46),gross=None):
    db.execute("INSERT INTO bank VALUES(?,?,?,?,?,?,?)",(acc,ref,p+i if gross is None else gross,p,i,posted,seen))
def message(db,key,ref,acc='NQ',p=P,i=I,seen=at(10,2)):
    db.execute("INSERT INTO advice VALUES(?,?,?,?,?,?)",(key,acc,ref,p,i,seen))
def base():
    db=start()
    credit(db,'D41')
    message(db,'M1','D41')
    message(db,'M2','D41',seen=at(10,6))
    return db
def check(db,instant,cut=None,sql=SQL):
    if cut is None: cut=instant
    if not 0<=instant<=cut<86400: raise ValueError('time window')
    args={'at':instant,'cut':cut}
    rows=[dict(r) for r in db.execute(sql,args)]
    credits=list(db.execute('SELECT account,ref,gross FROM bank WHERE posted<=:at AND seen<=:cut',args))
    keys={(r[0],r[1]) for r in credits}
    if len(rows)!=len(keys) or {(r['account'],r['ref']) for r in rows}!=keys:
        raise ValueError('credit population changed')
    missing=[r[0] for r in db.execute('SELECT id,account,ref FROM advice WHERE seen<=:cut ORDER BY id',args) if (r[1],r[2]) not in keys]
    # Deliberately incorrect report for comparison only
    faulty=db.execute("""SELECT COALESCE(sum(b.p),0) FROM bank b JOIN advice a
    USING(account,ref) WHERE b.posted<=:at AND b.seen<=:cut AND a.seen<=:cut""",args).fetchone()[0]
    totals={}
    for acc in sorted({x[0] for x in credits}):
        good=[r for r in rows if r['account']==acc and r['disposition']=='SUPPORTED']
        p=sum(r['p'] for r in good)
        i=sum(r['i'] for r in good)
        open_cash=sum(r['gross'] for r in rows if r['account']==acc and r['disposition']!='SUPPORTED')
        gross=sum(r['gross'] for r in credits if r['account']==acc)
        if p+i+open_cash!=gross: raise ValueError('gross reconciliation')
        totals[acc]=dict(principal=p,interest=i,held_gross=open_cash,gross=gross)
    return dict(economic_time=instant,knowledge_time=cut,wrong_join_principal=faulty,by_account=totals,unmatched_messages=missing,credits=rows)
def steps():
    db=base()
    yield 'D41',check(db,at(10,47))
    credit(db,'D42')
    yield 'Missing',check(db,at(10,47))
    message(db,'M3','D42',seen=at(10,48))
    yield 'Matched',check(db,at(10,48))
    message(db,'M4','D41',p=P-100,i=I+100,seen=at(10,49))
    yield 'Conflict',check(db,at(10,49))
    db.close()
def transfer():
    db=start()
    for acc,p,i in [('East',120000000,600000),('West',80000000,400000)]:
        credit(db,'D9',acc,p,i,at(10,5),at(10,6))
        message(db,acc+'-1','D9',acc,p,i,at(10,9))
    message(db,'E-2','D9','East',120000000,600000,at(10,11))
    credit(db,'D10','East',30000000,150000,at(10,14),at(10,19))
    message(db,'E-3','D10','East',30000000,150000,at(10,13))
    return [check(db,t,c) for t,c in [(at(10,15),at(10,15)),(at(10,15),at(10,19)),(at(10,19),at(10,19))]]
if __name__=='__main__':
    for name,r in steps():
        a=r['by_account']['NQ']
        print(f"{name:10} wrong USD {r['wrong_join_principal']/100:,.2f}   supported USD {a['principal']/100:,.2f}   held gross USD {a['held_gross']/100:,.2f}")
