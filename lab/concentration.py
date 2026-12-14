"""Q9 and I9. Fixed inventory, completed whole par lots, UTC minutes on 7 Dec 2026."""
import csv,json
from pathlib import Path
from collections import defaultdict
root=Path(__file__).parent/'q9'
M=10**6
def read(name):
    with (root/(name+'.csv')).open() as f:return list(csv.DictReader(f))
def sheet(rule='Q9',buy=(),sell=(),at=600,cut=600,records=None,positions=None):
    if rule not in ('Q9','I9') or not all(type(x)==int and 0<=x<1440 for x in (at,cut)) or cut<at:
        raise ValueError('terms or instant')
    pos=read('positions') if positions is None else positions
    reg=read('register') if records is None else records
    book={p['facility']:p for p in pos}
    if len(book)!=len(pos) or set(book)!={f'L{i:02}' for i in range(1,23)}|{'TP1','TP3','TP4','I3','I4','H1','H4'}:
        raise ValueError('inventory')
    opening={f for f,p in book.items() if p['kind']=='open'}
    if opening!={f'L{i:02}' for i in range(1,23)}|{'TP1'}:raise ValueError('opening')
    for p in pos:
        if not all(p.values()) or p['kind'] not in ('open','offer') or p['sector'] not in ('health','other') or int(p['usd'])<=0:raise ValueError('position')
    if sum(int(book[f]['usd']) for f in opening)!=90*M:raise ValueError('balance')
    for tickets,allowed in [(buy,set(book)-opening),(sell,opening)]:
        if len(set(tickets))!=len(tickets) or not set(tickets)<=allowed:raise ValueError('tickets')
    held=sorted((opening-set(sell))|set(buy))
    invested=sum(int(book[f]['usd']) for f in held)
    if not 0<invested<=100*M:raise ValueError('base or cash')
    by=defaultdict(list)
    seen={}
    for r in reg:
        if int(r['received'])>cut:continue
        ref=r['ref']
        if not all(r.values()) or not (0<=int(r['start'])<int(r['end'])<=1440 and 0<=int(r['received'])):raise ValueError('register')
        if ref in seen:
            if seen[ref]!=r:raise ValueError('conflicting reference')
            continue
        seen[ref]=r
        if int(r['start'])<=at<int(r['end']):by[r['borrower']].append(r)
    groups=defaultdict(int)
    health=0
    lines=[]
    missing=[]
    for f in held:
        p=book[f]
        amount=int(p['usd'])
        if p['sector']=='health':health+=amount
        hit=by[p['borrower']]
        g=None
        if len(hit)==1:
            g=hit[0]['group_id']
            groups[g]+=amount
        else:missing.append(f)
        lines.append([f,p['source'],p['borrower'],p['sector'],amount,g,sorted(r['ref'] for r in hit)])
    base=100*M if rule=='Q9' else invested
    # exact signed cents
    margin={g:7*base-100*v for g,v in groups.items()}
    health_margin=25*base-100*health
    failed=[g for g,x in margin.items() if x<0]
    if health_margin<0:failed.append('health')
    return dict(rule=rule,at=at,cut=cut,buy=sorted(buy),sell=sorted(sell),loans=invested,cash=100*M-invested,
                base=base,health=health,health_room_cents=health_margin,groups=dict(groups),room_cents=margin,
                unresolved=missing,failed=sorted(failed),status='fail' if failed else 'refer' if missing else 'pass',lines=lines)
sale=('L20','L21','L22')
def cases():
    for rule in ['Q9','I9']:
        for buy in [(),('TP4',),('TP3',),('TP4','TP3'),('H4',),('TP4','I4'),('TP4','H4'),('TP4','I3','H1')]:
            for sell in [(),sale]:
                if sum(int(p['usd']) for p in read('positions') if p['facility'] in buy)>10*M and not sell:continue
                yield sheet(rule,buy,sell)
    for t,c in [(569,569),(570,570),(570,582),(600,600)]:
        yield sheet('Q9',('TP4','TP3'),(),t,c)
if __name__=='__main__':print(json.dumps(list(cases()),indent=1))
