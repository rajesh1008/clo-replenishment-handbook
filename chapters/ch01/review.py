"""One-day, one-wire, synthetic screen. No trading endpoint."""
import sqlite3, json, hashlib
from datetime import date
from fractions import Fraction
from pathlib import Path
HERE=Path(__file__).resolve().parent
CUT='2026-06-12T10:15:00'
M=10**6

class Hold(Exception): pass

def seed():
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.executescript((HERE/'fixture.sql').read_text(encoding='utf8'))
    return db

def interest(principal, ref_bp, floor_bp, spread_bp, start, end):
    days=(date.fromisoformat(end)-date.fromisoformat(start)).days
    if days<0 or principal<0 or min(floor_bp,spread_bp)<0:
        raise ValueError('outside teaching terms')
    cents=Fraction(principal*(max(ref_bp,floor_bp)+spread_bp)*days,36000)
    return int(cents+Fraction(1,2))  # positive, nearest cent

def resolve_terms(db,cut,requested):
    if cut[:10]!='2026-06-12': raise Hold('OUTSIDE_SNAPSHOT')
    rows=db.execute("SELECT * FROM terms WHERE deal_id='NQ1' AND valid_from<=? AND known_at<=? ORDER BY valid_from DESC",(cut[:10],cut)).fetchall()
    if not rows or (len(rows)>1 and rows[0]['valid_from']==rows[1]['valid_from']):
        raise Hold('AMBIGUOUS_TERMS')
    t=dict(rows[0])
    if requested!=t['effective_amendment'] or (requested,t['cap_bp'],t['base'],t['clause_ref'])!=('A2',2500,100*M,'A2 §4'):
        raise Hold('UNREVIEWED_OR_STALE')
    return t

def evaluate_eligibility(db,ids,cut):
    if len(set(ids))!=len(ids): raise Hold('DUPLICATE')
    tickets=[]
    for key in sorted(ids):
        q=db.execute('SELECT * FROM quote JOIN facility USING(facility_id) WHERE facility_id=? AND known_at<=? AND expires>?',(key,cut,cut)).fetchone()
        if not q or q['settlement_date']!=cut[:10]: raise Hold('REQUOTE')
        if not q['rating_asof'] or q['rating_asof']>cut[:10] or not q['rating_received'] or q['rating_received']>cut:
            raise Hold('REFER_RATING')
        tickets.append(dict(q))
    return tickets

def build_pro_forma(db,qs,cut,t):
    wires=db.execute((HERE/'receipt.sql').read_text(),dict(cut=cut,deal='NQ1')).fetchall()
    if len(wires)!=1 or wires[0]['id']!='K77': raise Hold('UNCONFIRMED_RECEIPT')
    w=wires[0]
    due=interest(10*M,200,300,300,'2026-05-13','2026-06-12')
    if w['usd']!=w['allocated'] or w['principal_cash']!=10*M or w['interest_cash']*100!=due or w['usd']!=10050000:
        raise Hold('ALLOCATION')
    pos=db.execute("SELECT * FROM position JOIN facility USING(facility_id) WHERE deal_id='NQ1' AND test_date=? AND known_at<=?",(cut[:10],cut)).fetchall()
    if {p['facility_id'] for p in pos}!={'CL','TR','KT'} or any(p['eligible_par']!=p['adjusted_value'] for p in pos):
        raise Hold('SNAPSHOT')
    old=sum(p['eligible_par'] for p in pos)
    if old+w['principal_cash']!=t['base']: raise Hold('TIE_OUT')
    h=sum(p['eligible_par'] for p in pos if p['sector']=='health')
    return dict(principal_cash=w['principal_cash'],interest=w['interest_cash'],before=h,
                after=h+sum(q['par'] for q in qs if q['sector']=='health'),
                invested=old+sum(q['par'] for q in qs),cash_left=w['principal_cash']-sum(q['cost'] for q in qs))

def apply_waterfall(p):
    # A2 §2. No payment date today. Interest stays segregated.
    return dict(interest_held=p['interest'],principal_after=p['cash_left'],distributed=0)

def verify_tests(p,t):
    errors=[]
    if p['cash_left']<0: errors.append('FUNDING')
    if 10000*p['after']>t['cap_bp']*t['base']: errors.append('SECTOR')
    return errors

def draft_trade_list(ids,errors):
    return 'REJECT' if errors else ('DRAFT_ONLY' if ids else 'KEEP_CASH')

def run(db,ids=(),cut=CUT,requested='A2'):
    r=dict(ids=sorted(ids),deal='NQ1',cut=cut,requested=requested,unit='USD',authorised=False,steps=[])
    try:
        t=resolve_terms(db,cut,requested)
        r['terms']=t
        r['steps'].append('resolve_terms')
        qs=evaluate_eligibility(db,ids,cut)
        r['tickets']=qs
        r['steps'].append('evaluate_eligibility')
        p=build_pro_forma(db,qs,cut,t)
        r['position']=p
        r['steps'].append('build_pro_forma')
        r['accounts']=apply_waterfall(p)
        r['steps'].append('apply_waterfall')
        errors=verify_tests(p,t)
        r['reasons']=errors
        r['steps'].append('verify_tests')
        r['state']=draft_trade_list(ids,errors)
        r['steps'].append('draft_trade_list')
    except Hold as e:
        r.update(state='REFER' if str(e)=='REFER_RATING' else 'HOLD',reasons=[str(e)])
    raw=json.dumps(r,sort_keys=True)
    r['receipt']=hashlib.sha256(raw.encode()).hexdigest()
    db.execute('INSERT OR IGNORE INTO review VALUES(?,?,?,?,?,?)',(r['receipt'],cut[:10],r.get('position',{}).get('principal_cash'),r['state'],r.get('terms',{}).get('clause_ref'),raw))
    db.commit()
    return r

def sector(h,loans,add,cash,incl_cash):
    if min(h,loans,add,cash)<0 or h>loans or add>cash: raise ValueError
    d=loans+(cash if incl_cash else add)
    if not d: raise ValueError
    return Fraction(h+add,d)

def coverage(par,values,rest,debt,rule):
    if not values or debt<=0 or rest<0 or any(not 0<=v<=par for v in values): raise ValueError
    cuts=[par-v for v in values]
    if rule=='A': loss=max(cuts)
    elif rule=='B': loss=min(par,sum(cuts))
    else: raise ValueError
    adj=par-loss
    return adj,(rest+adj)*10>=11*debt

if __name__=='__main__':
    db=seed()
    rows=[run(db,ids) for ids in [(),('H10',),('I10',),('A',),('B',),('A','B'),('C',)]]
    rows.append(run(db,('H10',),requested='A1'))
    db.execute("UPDATE wire SET known_at='2026-06-12T11:20:00'")
    rows.append(run(db,('I10',)))
    print(json.dumps(rows,indent=2))
