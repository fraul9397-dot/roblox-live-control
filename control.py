import csv, io, json, sqlite3, threading, time, urllib.request, urllib.parse, os, tempfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parent
GAMES=[{'id':10781989082,'place':85582337467414,'name':'Work Pizza & Burger RP','edition':'V27 · Roblox 19','emoji':'🍕'}, {'id':10782408786,'place':130600062284818,'name':'Petopia: Hatch & Grow!','edition':'2.5 · Roblox 16','emoji':'🐾'}, {'id':10782192501,'place':97551933823328,'name':'Monster Garage','edition':'V3 · última registrada','emoji':'🏎️'}, {'id':10782149634,'place':125939428716317,'name':'Nacar Open Golf Masters','edition':'Última versión por confirmar','emoji':'⛳'}, {'id':10782139987,'place':71114401522443,'name':'Aqua Rush Water Park & Sports RP','edition':'V3 · última registrada','emoji':'🌊'}]
DB=Path(os.environ.get('HISTORY_DB', str(Path(tempfile.gettempdir())/'roblox_history.sqlite3')))
LOCK=threading.Lock()
STATE={'games':[dict(g,fresh=False) for g in GAMES],'last_attempt':None,'error':None}
def init():
    with sqlite3.connect(DB) as c:
        c.execute('CREATE TABLE IF NOT EXISTS samples (id INTEGER, ts INTEGER, playing INTEGER, visits INTEGER, favorites INTEGER, likes INTEGER, dislikes INTEGER, PRIMARY KEY(id,ts))')
def get(url):
    req=urllib.request.Request(url,headers={'User-Agent':'RobloxLiveControl/3.0','Accept':'application/json'})
    with urllib.request.urlopen(req,timeout=12) as res: return json.load(res)
def number(x): return x if type(x) is int and x>=0 else None
def poll():
    ts=int(time.time()); ids=','.join(str(g['id']) for g in GAMES); error=None; votes={}; data={}
    query=urllib.parse.urlencode({'universeIds':ids})
    try: data={x['id']:x for x in get('https://games.roblox.com/v1/games?'+query)['data']}
    except Exception as e: error='Datos principales: '+str(e)
    if data:
        try: votes={x['id']:x for x in get('https://games.roblox.com/v1/games/votes?'+query)['data']}
        except Exception as e: error='Valoraciones: '+str(e)
    result=[]
    with sqlite3.connect(DB) as c:
        c.row_factory=sqlite3.Row
        for g in GAMES:
            x=data.get(g['id']); v=votes.get(g['id'],{}); item=dict(g)
            if x and x.get('rootPlaceId')==g['place'] and number(x.get('playing')) is not None and number(x.get('visits')) is not None:
                sample=(g['id'],ts,number(x.get('playing')),number(x.get('visits')),number(x.get('favoritedCount')),number(v.get('upVotes')),number(v.get('downVotes')))
                c.execute('INSERT OR REPLACE INTO samples VALUES(?,?,?,?,?,?,?)',sample)
                item.update(name=x.get('name') or g['name'],updated=x.get('updated'),fresh=True)
            else: item['fresh']=False
            last=c.execute('SELECT * FROM samples WHERE id=? ORDER BY ts DESC LIMIT 1',(g['id'],)).fetchone()
            if last:
                item.update(dict(last))
                first=c.execute('SELECT * FROM samples WHERE id=? AND ts>=? ORDER BY ts LIMIT 1',(g['id'],ts-86400)).fetchone()
                if first:
                    item['delta']=last['visits']-first['visits'] if last['visits'] is not None and first['visits'] is not None and last['visits']>=first['visits'] else None
                    item['coverage']=last['ts']-first['ts']; item['peak']=c.execute('SELECT MAX(playing) FROM samples WHERE id=? AND ts>=?',(g['id'],ts-86400)).fetchone()[0]
            result.append(item)
        c.execute('DELETE FROM samples WHERE ts<?',(ts-7*86400,))
    with LOCK: STATE.update(games=result,last_attempt=ts,error=error)
def loop():
    while True:
        try: poll()
        except Exception:
            with LOCK:
                STATE.update(error='Consulta temporalmente no disponible',last_attempt=int(time.time()))
                for g in STATE['games']: g['fresh']=False
        time.sleep(60)
def servers(place):
    if place not in [g['place'] for g in GAMES]: raise ValueError('Place no autorizado')
    data=get(f'https://games.roblox.com/v1/games/{place}/servers/Public?sortOrder=Desc&limit=100')
    return {'servers':[{k:s.get(k) for k in ('playing','maxPlayers','ping','fps')} for s in data['data']],'partial':bool(data.get('nextPageCursor')),'ts':int(time.time())}
class Handler(BaseHTTPRequestHandler):
    def send(self,data,typ='application/json; charset=utf-8',status=200):
        if isinstance(data,str): data=data.encode('utf-8')
        self.send_response(status);self.send_header('Content-Type',typ);self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(data)));self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)
    def do_GET(self):
        u=urllib.parse.urlsplit(self.path); q=urllib.parse.parse_qs(u.query)
        try:
            if u.path=='/health':return self.send('{"ok":true}')
            if u.path=='/':return self.send((ROOT/'index.html').read_bytes(),'text/html; charset=utf-8')
            if u.path=='/api/status':
                with LOCK: out=json.dumps(STATE,ensure_ascii=False)
                return self.send(out)
            if u.path=='/api/history':
                hours=min(max(int(q.get('hours',['24'])[0]),1),168)
                with sqlite3.connect(DB) as c:
                    c.row_factory=sqlite3.Row
                    rows=[dict(r) for r in c.execute('SELECT * FROM samples WHERE ts>=? ORDER BY ts',(int(time.time())-hours*3600,))]
                return self.send(json.dumps(rows))
            if u.path=='/api/servers':return self.send(json.dumps(servers(int(q['place'][0]))))
            return self.send('{}',status=404)
        except Exception: return self.send('{"error":"Consulta no disponible"}',status=502)
    def log_message(self,*args):pass
if __name__=='__main__':
    init()
    threading.Thread(target=loop,daemon=True).start()
    server=ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','10000'))),Handler)
    print('Roblox Live Control ready',flush=True)
    server.serve_forever()
