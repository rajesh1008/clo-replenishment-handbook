"""SR7 fictional, read-only single purchase screen. All times UTC, whole dollars."""
from pathlib import Path
from hashlib import sha256
from datetime import datetime
import json
root=Path(__file__).with_name('terms')
def digest(b):return sha256(b).hexdigest()
pins={'inventory.json': '75853ab2bddb177c04193ded0d5b86a0bf8912c518db1cd4c38e50f0f6a0feda', 'B.review': 'fe531ae98298facd9102a743385622a86489396d0cd88b3a0513191448b0949f', 'BS.review': 'fb33e48838194096a909c2496cff78cab92c6ca6fdc6611795c196183ab4209a'}
def packet():
    return {f.name:f.read_bytes() for f in root.iterdir() if f.is_file()}
def search(d):
    inv=json.loads(d['inventory.json'])
    hits=[k for k in inv if b'Eligible Principal' in d.get(k,b'')]
    local=[k for k in hits if inv[k]['deal']=='SR7']
    return hits,local,[k for k in local if inv[k]['role'] in ('base','change')]
def walk(g):
    seen=set()
    def visit(k,path):
        if k in path: raise ValueError('cycle '+','.join(path+[k]))
        if k in seen:return
        if k not in g and k not in ('event','written','suspended','launch','face','clean'):
            raise ValueError('undefined '+k)
        for child in g.get(k,[]):visit(child,path+[k])
        seen.add(k)
    visit('screen',[])
    if set(g)-seen:raise ValueError('disconnected')
def stamp(t):
    return type(t)==str and len(t)==16 and datetime.fromisoformat(t).isoformat(timespec='minutes')==t
def screen(d,event='2026-12-01T10:00',cut='2026-12-01T09:40',face=4100000,clean=3936000,
           written=True,suspended=False,launch=None,chain=None,deal='SR7'):
    out=dict(deal=deal,event=event,cut=cut,mode='pending',trace=[])
    def done(status,reason,value=None):
        return dict(out,status=status,reason=reason,usd=value)
    def hold(reason):return done('refer',reason)
    try:
        if deal!='SR7' or not stamp(event) or not stamp(cut):return hold('scope')
        out['mode']='replay' if cut>=event else 'draft'
        if cut<'2026-10-30T12:00':return hold('inventory unavailable')
        if digest(d['inventory.json'])!=pins['inventory.json']:return hold('inventory')
        required='BS' if event>='2026-12-01T00:00' else 'B'
        out['chain']=required
        if chain is not None and chain!=required:return hold('wrong chain')
        if 'S' in required and cut<'2026-12-01T09:15':return hold('missing S')
        rule=json.loads(d[required+'.json'])
        walk(rule['graph'])
        for k in required:
            if k not in d:return hold('missing '+k)
            lines=d[k].decode().splitlines()
            if not any(x.startswith('D|') for x in lines):return hold('undefined D')
            if digest(d[k])!=rule['files'][k]:return hold('source changed')
        for key,(file,line) in rule['spans'].items():
            name=d[file].decode().splitlines()[line-1].split('|')[0]
            if name!=('D' if key=='prior' else key):return hold('span')
        out['trace'].append('text '+required)
        receipt=required+'.review'
        if receipt not in d or digest(d[receipt])!=pins[receipt]:return hold('receipt')
        sign=json.loads(d[receipt])
        if cut<sign['at']:return hold('await review')
        if digest(d[required+'.json'])!=sign['sha']:return hold('mapping')
        out['trace'].append('review '+sign['sha'])
        if not '2026-11-01T00:00'<=event<'2026-12-10T00:00':return done('fail','T')
        if type(suspended)!=bool:return hold('H')
        if suspended:return done('fail','H')
        if type(written)!=bool:return hold('A')
        if not written:return done('fail','A')
        out['trace'].append('T H A clear')
        if event<'2026-11-05T00:00':
            if type(launch)!=bool:return hold('X')
            if launch:return done('pass','X')
        if type(face)!=int or face<=0:return hold('face')
        val=face
        if rule['method']=='lower_clean':
            if type(clean)!=int or clean<=0:return hold('clean')
            val=min(face,clean)
        out['trace'].append(rule['method'])
        return done('pass' if val>=rule['minimum_usd'] else 'fail','M',val)
    except (TypeError,KeyError,IndexError,ValueError,AttributeError) as e:
        return hold('packet '+str(e))
def window(event,colour,sale,before,waiting,after):
    try:
        if not stamp(event) or colour not in ('blue','amber') or sale not in ('ordinary','rescue'):return 'refer'
    except ValueError:return 'refer'
    if not '2026-12-08T00:00'<=event<'2026-12-11T00:00':return 'fail'
    start=before if sale=='ordinary' else waiting
    if any(type(x)!=int or x<0 for x in ([after] if colour=='blue' else [after,start])):return 'refer'
    tolerance=0 if colour=='blue' else max(0,100-start)
    return 'pass' if max(0,100-after)<=tolerance else 'fail'
def run():
    d=packet()
    cases={t:screen(d,cut='2026-12-01T'+t) for t in ('09:00','09:15','09:39','09:40')}
    cases['stale']=screen(d,chain='B')
    cases['missing']=screen(dict(d,S=d['S'].splitlines()[0]))
    cases['nov']=screen(d,event='2026-11-30T23:59',cut='2026-11-30T20:00')
    cases['window']={c+' '+s:window('2026-12-10T23:59',c,s,98,94,96) for c in ('amber','blue') for s in ('ordinary','rescue')}
    return cases
if __name__=='__main__':print(json.dumps(run(),indent=2))
