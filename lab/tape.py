"""T1 fixed, fully delivered AW7 snapshot. Read only. USD, UTC minutes."""
from pathlib import Path
from datetime import datetime
from fractions import Fraction as F
import csv,json,sqlite3
root=Path(__file__).with_name('alder')
tables=('fill','notice','cash','mark')
def source():
    data={}
    for name in tables+('raw',):
        with (root/(name+'.csv')).open(newline='') as f:data[name]=list(csv.DictReader(f))
    return data

def size(amount,basis,quote=9700,days=0,charge_cents=0):
    if any(type(v)!=int or v<0 for v in (amount,quote,days,charge_cents)) or not 0<quote<=20000 or days>90:
        raise ValueError('domain')
    if basis not in ('face','cash'):raise ValueError('amount basis')
    unit=10*quote+25*days
    if basis=='face':
        if amount%100000 or not 0<amount<=12000000:raise ValueError('quantity')
        n=amount//100000
    else:n=min(120,max(0,amount*100-charge_cents)//(100*unit))
    return dict(lots=n,face=n*100000,clean=n*10*quote,accrued=n*days*25,
                cents=n*unit*100+(charge_cents if n else 0))

def quote(raw,at):
    stamp(at)
    if raw!=[dict(deal='NQ1',facility='AW7',amount='10000000',currency='USD',price='97')]:
        raise ValueError('different export')
    if at<'2026-09-28T10:20':raise ValueError('amount basis')
    if at>='2026-09-28T11:00':raise ValueError('expired')
    return size(int(raw[0]['amount']),'cash',100*int(raw[0]['price']),30)

def splits(minimum=1):
    if type(minimum)!=int or not 1<=minimum<=60:raise ValueError('terms')
    rows=[(a+b,10000000-97750*a-98250*b,a,b) for a in range(61) for b in range(61)
          if (b==0 or b>=minimum) and 97750*a+98250*b<=10000000]
    return max(rows)

def stamp(t):
    if datetime.fromisoformat(t).isoformat(timespec='minutes')!=t or len(t)!=16:raise ValueError('UTC minute')
    return t

def snapshot(data,position,cut):
    if stamp(position)>stamp(cut) or not position.startswith('2026-11-02') or not cut.startswith('2026-11-02'):
        raise ValueError('outside report day')
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    try:
        db.executescript((root/'schema.sql').read_text())
        for table in tables:
            fields={r[1]:r[2] for r in db.execute('PRAGMA table_info('+table+')')}
            for row in data[table]:
                if stamp(row['known'])>cut:continue
                if set(row)!=set(fields) or not all(row.values()):raise ValueError('fields')
                if (row['deal'],row['facility'])!=('NQ1','AW7'):raise ValueError('unmatched owner')
                if stamp(row['effective'])>row['known']:raise ValueError('premature')
                if table=='notice' and row['effective']!='2026-11-02T09:00':raise ValueError('changed effective time')
                if row['effective']>position:continue
                for k,v in fields.items():
                    if v=='INTEGER' and (not row[k].isascii() or not row[k].isdecimal() or len(row[k])>10):
                        raise ValueError('integer')
                db.execute('INSERT INTO '+table+' VALUES('+','.join('?' for _ in fields)+')',[row[k] for k in fields])
        if sorted(r[0] for r in db.execute('select ref from fill'))!=['E60','W42']:raise ValueError('fill manifest')
        if db.execute('select ref from notice group by ref having max(rev)<>count(*)').fetchone():raise ValueError('revision gap')
        if db.execute('select ref from cash except select ref from notice').fetchone():raise ValueError('orphan cash')
        if position>='2026-11-02T09:00' and not db.execute("select 1 from notice where ref='R10'").fetchone():
            raise ValueError('await advice')
        if db.execute('select 1 from cash c join notice n using(ref) where n.rev=(select max(rev) from notice where ref=c.ref) and (c.usd<>n.usd or c.effective<>n.effective)').fetchone():
            raise ValueError('cash conflict')
        out=dict(db.execute((root/'position.sql').read_text(),dict(deal='NQ1',facility='AW7',position=position)).fetchone())
        if min(out['outstanding'],10000000-out['clean']-out['accrued'])<0:raise ValueError('balance')
        p=out['approved_price']
        out['estimate']=F(p*out['outstanding'],10000) if p is not None else None
        return out
    except sqlite3.IntegrityError as exc:raise ValueError('duplicate key or invalid term') from exc
    finally:db.close()

def run():
    d=source()
    result={'single':quote(d['raw'],'2026-09-28T10:20'),'combinations':[splits(m) for m in (1,50,60)]}
    for a,b in [('08:59','12:00'),('09:00','09:04'),('10:00','10:00'),('10:00','11:15'),('12:00','12:00')]:
        try:result[a+'/'+b]=snapshot(d,'2026-11-02T'+a,'2026-11-02T'+b)
        except ValueError as e:result[a+'/'+b]=str(e)
    return result
if __name__=='__main__':print(json.dumps(run(),default=str,indent=2))
