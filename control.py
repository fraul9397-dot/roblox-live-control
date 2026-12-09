import csv, io, json, sqlite3, threading, time, urllib.request, urllib.parse, os, tempfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parent
GAMES=[{'id':10781989082,'place':85582337467414,'name':'Work Pizza & Burger RP','edition':'V35 · publicación informada','emoji':'🍕'}, {'id':10782408786,'place':130600062284818,'name':'Petopia: Hatch & Grow!','edition':'2.5 · Roblox 16','emoji':'🐾'}, {'id':10782192501,'place':97551933823328,'name':'Monster Garage','edition':'V5 preparada · publicación por confirmar','emoji':'🏎️'}, {'id':10782149634,'place':125939428716317,'name':'Nacar Open Golf Masters','edition':'Última versión por confirmar','emoji':'⛳'}, {'id':10782139987,'place':71114401522443,'name':'Aqua Rush Water Park & Sports RP','edition':'V3 · última registrada','emoji':'🌊'}]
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

# V4: authenticated creator analytics, official Roblox Open Cloud.
import hmac, re, urllib.error
from datetime import timedelta
METRICS = {
 'DailyRevenue': ['Ingresos (Robux)', ['RevenueSource','BalanceType','Platform','Country']],
 'ItemMonetizationRevenue': ['Robux gastados (no ingresos netos)', ['ProductKey','ProductType','SalesLocation']],
 'PayingUsers': ['Compradores únicos por periodo', ['Platform','Country']],
 'PayingUsersCVR': ['Conversión de compradores', ['Platform','Country']],
 'AverageRevenuePerPayingUser': ['ARPPU (Robux)', ['Platform','Country']],
 'AverageRevenuePerUser': ['ARPDAU (Robux)', ['Platform','Country']],
 'DailyActiveUsers': ['Usuarios activos diarios', ['Platform','Country','AgeGroupV2','IsNewUser']],
 'Visits': ['Sesiones', ['Platform','Country','IsNewUser']],
 'AverageSessionLengthMinutes': ['Duración media de sesión (min)', ['Platform','Country']],
 'AveragePlayTimeMinutesPerDAU': ['Tiempo de juego por usuario (min)', ['Platform','Country']],
 'ForwardD1Retention': ['Retención D1', ['Platform','Country','AcquisitionSource']],
 'ForwardD7Retention': ['Retención D7', ['Platform','Country','AcquisitionSource']],
 'ForwardD30Retention': ['Retención D30', ['Platform','Country','AcquisitionSource']],
 'UniqueUsersWithImpressions': ['Usuarios con impresiones', ['AcquisitionSource','Platform']],
 'UniqueUsersWithClicks': ['Usuarios con visita a ficha', ['AcquisitionSource','Platform']],
 'UniqueUsersWithPlaySessions': ['Usuarios con sesiones', ['AcquisitionSource','Platform']],
 'RFYQualifiedPTR': ['Tasa de juego cualificado (recomendaciones)', []],
 'ClientFpsAvg': ['FPS cliente promedio', ['Platform','OperatingSystem','PlaceVersion']],
 'ClientCrashCount': ['Cierres inesperados cliente', ['Platform','OperatingSystem','PlaceVersion']],
 'ClientCrashRate15m': ['Tasa de cierres cliente', ['Platform','OperatingSystem']],
 'PeakConcurrentPlayers': ['Pico de simultáneos', ['Platform']],
 'ClientMemoryUsageAvg': ['Memoria cliente promedio', ['Platform','OperatingSystem']],
 'EconomyTransactionCount': ['Transacciones economía interna', ['CurrencyType','FlowType','ItemSku']],
 'EconomyTransactionAmount': ['Importe economía interna', ['CurrencyType','FlowType','ItemSku']],
 'ThumbnailImpressions': ['Impresiones de miniaturas', ['ThumbnailAsset']],
 'AdsPublisherReportingTotalRevenueRobux': ['Ingresos publicitarios (Robux)', ['AdFormat','Platform']],
 'AdsPublisherReportingTotalImpressions': ['Impresiones publicitarias', ['AdFormat','Platform']],
 'TotalAbuseReports': ['Reportes de abuso', ['AbuseCategory','AbuseChannel']]
}
PERFORMANCE={'ClientFpsAvg','ClientCrashCount','ClientCrashRate15m','PeakConcurrentPlayers','ClientMemoryUsageAvg'}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
CLOUD=urllib.request.build_opener(NoRedirect())
def cloud(path,body=None):
    key=os.environ.get('ROBLOX_ANALYTICS_KEY','')
    if not key: raise ValueError('Falta ROBLOX_ANALYTICS_KEY en Render')
    req=urllib.request.Request('https://apis.roblox.com/'+path,data=json.dumps(body).encode() if body is not None else None,headers={'x-api-key':key,'Content-Type':'application/json','Accept':'application/json'})
    with CLOUD.open(req,timeout=10) as r: return json.load(r)
def allowed_game(uid):
    if uid not in [g['id'] for g in GAMES]: raise ValueError('Juego no autorizado')
def analytics(uid,metric,days,gran,dimension):
    allowed_game(uid)
    if metric not in METRICS or dimension not in ['']+METRICS[metric][1]: raise ValueError('Métrica o dimensión no admitida')
    if days not in (1,7,14,28,30,90): raise ValueError('Periodo no admitido')
    if metric in PERFORMANCE and days>28: raise ValueError('Rendimiento: máximo 28 días')
    if gran not in ('OneDay','OneHour','None'): raise ValueError('Intervalo no admitido')
    if gran=='OneHour' and metric not in PERFORMANCE|{'ItemMonetizationRevenue','EconomyTransactionCount','EconomyTransactionAmount','ThumbnailImpressions','AdsPublisherReportingTotalRevenueRobux','AdsPublisherReportingTotalImpressions'}: raise ValueError('Esta métrica requiere intervalo diario')
    if gran=='None' and metric in PERFORMANCE|{'ForwardD1Retention','ForwardD7Retention','ForwardD30Retention','RFYQualifiedPTR','TotalAbuseReports'}: raise ValueError('Esta métrica requiere serie temporal')
    end=datetime.now(timezone.utc)
    if gran!='OneHour': end=end.replace(hour=0,minute=0,second=0,microsecond=0)
    else: end=end.replace(minute=0,second=0,microsecond=0)
    start=end-timedelta(days=days)
    stamp=lambda x:x.isoformat().replace('+00:00','Z')
    body={'metric':metric,'granularity':gran,'startTime':stamp(start),'endTime':stamp(end)}
    if dimension: body['breakdown']=[dimension]
    if dimension and gran=='None':body['limit']=30
    r=cloud(f'analytics-query-api/v1/universes/{uid}/metrics',body)
    deadline=time.monotonic()+14
    while not r.get('done') and time.monotonic()<deadline:
        path=r.get('path','')
        if not re.fullmatch(r'v1/universes/'+str(uid)+r'/operations/metrics/[A-Za-z0-9._~-]+',path): raise ValueError('Ruta de operación inválida')
        time.sleep(1.5)
        r=cloud('analytics-query-api/'+path)
    if not r.get('done'): return {'pending':True,'message':'Roblox sigue procesando. Consulta un intervalo menor o reintenta.'}
    if r.get('error'): return {'error':'Roblox rechazó la consulta: '+str(r['error'].get('message',''))[:300]}
    return {'values':r.get('response',{}).get('values',[]),'start':stamp(start),'end':stamp(end),'metric':metric,'ts':int(time.time())}
def passes(uid,private=False):
    allowed_game(uid)
    rows=[];token='';seen=set()
    for _ in range(20):
        query=urllib.parse.urlencode({'pageSize':100,**({'pageToken':token} if token else {}),**({} if private else {'passView':'Full'})})
        path=f'game-passes/v1/universes/{uid}/game-passes'+('/creator' if private else '')+'?'+query
        r=cloud(path) if private else get('https://apis.roblox.com/'+path)
        items=r.get('gamePasses',r.get('data'))
        if not isinstance(items,list):raise ValueError('Respuesta de catálogo no reconocida')
        for p in items:
            rows.append({'id':p.get('id',p.get('gamePassId')),'name':p.get('displayName') or p.get('name'),'price':p.get('price',p.get('priceInRobux')),'isForSale':p.get('isForSale')})
        token=r.get('nextPageToken') or ''
        if not token:return {'items':rows,'partial':False,'ts':int(time.time())}
        if token in seen:break
        seen.add(token)
    return {'items':rows,'partial':True,'ts':int(time.time())}
def private_ok(handler):
    secret=os.environ.get('CONTROL_PASSWORD','')
    supplied=handler.headers.get('X-Control-Password','')
    return len(secret)>=16 and hmac.compare_digest(secret.encode(),supplied.encode())

CREATOR_PAGE="<!doctype html><html lang=\"es\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>DevGamesRoblox · Creator Control</title><style>\n:root{color-scheme:dark;--bg:#0b1020;--card:#152036;--line:#34445f;--muted:#aab9cf;--accent:#64e5aa}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#ecf4ff;font:15px system-ui}main{max-width:1200px;margin:auto;padding:20px}h1{font-size:clamp(24px,5vw,36px)}h2{font-size:19px}small,p{color:var(--muted);line-height:1.55}.tag{color:var(--accent);font-weight:bold;letter-spacing:2px}.panel{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin:14px 0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}label{display:flex;flex-direction:column;gap:6px;color:var(--muted)}input,select,button,a.btn{font:inherit;color:inherit;background:#20314a;border:1px solid #435674;border-radius:8px;padding:11px;min-height:44px;max-width:100%}button,a.btn{cursor:pointer;text-decoration:none;display:inline-block}button.primary{background:#176449}button:disabled{opacity:.5}a{color:#9edbff}.scroll{overflow:auto;max-height:520px}table{width:100%;border-collapse:collapse;white-space:nowrap}td,th{padding:9px;text-align:left;border-bottom:1px solid var(--line)}th{position:sticky;top:0;background:var(--card)}#message,#passMessage{white-space:pre-wrap;color:#ffd2a1}canvas{width:100%;height:240px;display:block}.row{display:flex;flex-wrap:wrap;gap:10px;align-items:center}.num{font-size:24px;color:var(--accent)}@media(max-width:500px){main{padding:12px}.panel{padding:12px}}\n</style><main><div class=\"tag\">DEVGAMESROBLOX / CONTROL V4</div><h1>Audiencia y monetización</h1><p>Datos oficiales · cinco experiencias · acceso privado de solo lectura</p><div class=\"row\"><a class=\"btn\" href=\"/\">← Audiencia en directo</a><a class=\"btn\" target=\"_blank\" rel=\"noopener\" href=\"https://create.roblox.com/dashboard/credentials\">Credenciales Roblox</a></div>\n<section class=\"panel\"><h2>1. Selección de juego</h2><div class=\"grid\"><label>Experiencia<select id=\"game\"></select></label><label>Contraseña privada<input id=\"password\" type=\"password\" autocomplete=\"current-password\" placeholder=\"CONTROL_PASSWORD\"></label></div><p>La contraseña se usa únicamente para consultar el servidor. No se guarda en el navegador. La clave API permanece en Render.</p><div id=\"links\" class=\"row\"></div></section>\n<section class=\"panel\"><h2>2. Catálogo de pases</h2><div class=\"row\"><button id=\"passes\">Consultar catálogo público</button><button id=\"privatePasses\">Consultar catálogo de creador</button></div><p id=\"passMessage\">Selecciona un juego. El catálogo público puede omitir pases no vendidos o precios. El de creador requiere permiso adicional de lectura de pases.</p><div class=\"scroll\"><table><thead><tr><th>Pase</th><th>ID</th><th>Precio R$</th><th>En venta</th></tr></thead><tbody id=\"passRows\"></tbody></table></div></section>\n<section class=\"panel\"><h2>3. Analítica oficial de Creator Hub</h2><div class=\"grid\"><label>Métrica<select id=\"metric\"></select></label><label>Periodo<select id=\"days\"><option value=\"1\">Último día completo</option><option value=\"7\" selected>7 días</option><option value=\"14\">14 días</option><option value=\"28\">28 días</option><option value=\"30\">30 días</option><option value=\"90\">90 días</option></select></label><label>Intervalo<select id=\"gran\"><option value=\"OneDay\">Diario</option><option value=\"OneHour\">Por hora (si compatible)</option><option value=\"None\">Total / agregado</option></select></label><label>Desglose<select id=\"dimension\"></select></label></div><div class=\"row\" style=\"margin-top:14px\"><button class=\"primary\" id=\"query\">Consultar juego</button><button id=\"all\">Comparar los cinco</button><button id=\"csv\" disabled>Exportar CSV</button></div><p id=\"message\" role=\"status\">Sin consulta. Los días se calculan en UTC; no incluyen el día en curso. El gasto en Robux no equivale a ingresos netos.</p><div id=\"summary\" class=\"grid\"></div><canvas id=\"chart\" aria-label=\"Gráfico de métricas\"></canvas><div class=\"scroll\"><table><thead><tr><th>Juego</th><th>Desglose</th><th>Fecha UTC</th><th>Valor API</th><th>Estado</th></tr></thead><tbody id=\"rows\"></tbody></table></div></section>\n<section class=\"panel\"><h2>4. Acceso y límites</h2><p>Configura ROBLOX_ANALYTICS_KEY con permiso universe.analytics:read para los cinco universos y CONTROL_PASSWORD de al menos 16 caracteres en Render. Para pases privados añade el permiso de lectura correspondiente. Los datos pueden tener retrasos, restricciones o no existir todavía. No se estiman ventas ni se convierten Robux a euros. Los datos de saldo, transacciones individuales, moderación y elegibilidad que no exponga la API se consultan en Creator Hub.</p><a href=\"https://create.roblox.com/docs/cloud/guides/analytics\" target=\"_blank\" rel=\"noopener\">Documentación oficial</a></section></main>\n<script>\nconst $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>\"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',\"'\":'&#39;'}[c])),fmt=n=>n==null?'—':typeof n==='number'?n.toLocaleString('es-ES',{maximumFractionDigits:6}):String(n);\nlet games=[],metrics={},rows=[],busy=false;\nconst opt=(v,l)=>'<option value=\"'+esc(v)+'\">'+esc(l)+'</option>';\nasync function req(path,auth=false){const r=await fetch(path,{cache:'no-store',headers:auth?{'X-Control-Password':$('#password').value}:{}});const d=await r.json();if(!r.ok||d.error)throw Error(d.error||'HTTP '+r.status);return d}\nfunction game(){return games.find(g=>String(g.id)===$('#game').value)}\nfunction links(){const g=game();if(!g)return;const base='https://create.roblox.com/dashboard/creations/experiences/'+g.id;$('#links').innerHTML='<a class=\"btn\" target=\"_blank\" rel=\"noopener\" href=\"'+base+'/overview\">Creator Hub</a><a class=\"btn\" target=\"_blank\" rel=\"noopener\" href=\"'+base+'/manage-audience\">Audiencia / elegibilidad</a><a class=\"btn\" target=\"_blank\" rel=\"noopener\" href=\"https://www.roblox.com/games/'+g.place+'\">Jugar</a>';$('#passRows').innerHTML='';$('#passMessage').textContent='Catálogo pendiente de consulta.'}\nfunction dims(){const m=metrics[$('#metric').value];$('#dimension').innerHTML=opt('','Sin desglose')+(m?m[1].map(x=>opt(x,x)).join(''):'')}\nasync function catalog(priv){const g=game();if(!g)return;$('#passRows').innerHTML='';$('#passMessage').textContent='Consultando '+g.name+'…';try{const d=await req('/api/catalog?uid='+g.id+'&private='+(priv?'1':'0'),priv);if(game().id!==g.id)return;$('#passRows').innerHTML=d.items.map(x=>'<tr><td>'+esc(x.name)+'</td><td>'+esc(x.id)+'</td><td>'+fmt(x.price)+'</td><td>'+(x.isForSale===true?'Sí':x.isForSale===false?'No':'No informado')+'</td></tr>').join('');$('#passMessage').textContent=d.items.length+' pases devueltos · '+(d.partial?'lista parcial':'paginación completada')+' · '+new Date(d.ts*1000).toLocaleString('es-ES')}catch(e){$('#passMessage').textContent=e.message}}\nfunction draw(){const c=$('#chart'),w=c.clientWidth,h=240,d=devicePixelRatio||1;c.width=w*d;c.height=h*d;const x=c.getContext('2d');x.scale(d,d);x.clearRect(0,0,w,h);x.font='12px system-ui';x.fillStyle='#aab9cf';const rr=rows.filter(r=>typeof r.value==='number'&&Number.isFinite(r.value)&&r.status!=='NotStatisticallySignificant'&&Number.isFinite(Date.parse(r.time)));if(!rr.length){x.fillText('Sin datos numéricos para graficar',14,30);return}const ts=rr.map(r=>Date.parse(r.time)),min=Math.min(...ts),max=Math.max(...ts),lo=Math.min(0,...rr.map(r=>r.value)),hi=Math.max(0,...rr.map(r=>r.value));const groups=new Map();rr.forEach(r=>{const k=r.game+' / '+r.dimension;if(!groups.has(k))groups.set(k,[]);groups.get(k).push(r)});const L=64,R=w-16,T=18,B=h-30;for(let i=0;i<5;i++){const y=B-(B-T)*i/4;x.strokeStyle='#34445f';x.beginPath();x.moveTo(L,y);x.lineTo(R,y);x.stroke();x.fillText(fmt(lo+(hi-lo)*i/4).slice(0,11),3,y+4)}let j=0;for(const ar of groups.values()){if(j>=12)break;x.strokeStyle=x.fillStyle=['#64e5aa','#79b6ff','#f2ca78','#c8a4ff','#ff8686','#48dce1'][j++%6];x.beginPath();ar.sort((a,b)=>Date.parse(a.time)-Date.parse(b.time)).forEach((r,i)=>{const px=min===max?(L+R)/2:L+(R-L)*(Date.parse(r.time)-min)/(max-min),py=B-(B-T)*(r.value-lo)/(hi-lo||1);if(i===0)x.moveTo(px,py);else x.lineTo(px,py)});x.stroke();for(const r of ar){const px=min===max?(L+R)/2:L+(R-L)*(Date.parse(r.time)-min)/(max-min),py=B-(B-T)*(r.value-lo)/(hi-lo||1);x.beginPath();x.arc(px,py,2.5,0,Math.PI*2);x.fill()}}x.fillStyle='#aab9cf';x.fillText(new Date(min).toISOString().slice(0,10),L,h-8);if(max!==min)x.fillText(new Date(max).toISOString().slice(0,10),Math.max(L,R-76),h-8)}\nfunction render(){const shown=rows.slice(0,3000);$('#rows').innerHTML=shown.map(r=>'<tr><td>'+esc(r.game)+'</td><td>'+esc(r.dimension)+'</td><td>'+esc(r.time)+'</td><td>'+esc(fmt(r.value))+'</td><td>'+esc(r.status)+'</td></tr>').join('');$('#summary').innerHTML='<div><small>Puntos recibidos</small><div class=\"num\">'+rows.length+'</div></div><div><small>Filas visibles</small><div class=\"num\">'+shown.length+'</div></div><div><small>Sin sumar usuarios ni porcentajes</small><div>Valores originales de Roblox</div></div>';$('#csv').disabled=!rows.length;draw()}\nasync function query(all){if(busy)return;busy=true;$('#query').disabled=$('#all').disabled=true;rows=[];render();const selected=all?games:[game()];const params=new URLSearchParams({metric:$('#metric').value,days:$('#days').value,gran:$('#gran').value,dimension:$('#dimension').value});let errors=[];try{for(const g of selected){if(!g)continue;$('#message').textContent='Consultando '+g.name+'…';try{const d=await req('/api/analytics?uid='+g.id+'&'+params,true);if(d.pending){errors.push(g.name+': '+d.message);continue}if(!d.values.length)errors.push(g.name+': sin datos devueltos');for(const s of d.values){const dimension=(s.breakdowns||[]).map(b=>b.dimension+': '+(b.displayValue||b.value)).join(' / ')||'Total';for(const p of s.dataPoints||[])rows.push({game:g.name,metric:d.metric,dimension,time:p.time,value:p.stringValues?.length?p.stringValues.join(' / '):p.value,status:p.status||'No informado'})}}catch(e){errors.push(g.name+': '+e.message)}render()}$('#message').textContent='Consulta completada. '+(errors.length?'\\n'+errors.join('\\n'):'Datos recibidos de Roblox. Las fechas y estados son los de la API.');}finally{busy=false;$('#query').disabled=$('#all').disabled=false}}\n$('#csv').onclick=()=>{const fields=['game','metric','dimension','time','value','status'];const quote=v=>'\"'+String(v??'').replace(/\"/g,'\"\"')+'\"';const safe=v=>typeof v==='string'&&/^[=+\\-@\\t\\r]/.test(v)?\"'\"+v:v;const lines=[fields.join(','),...rows.map(r=>fields.map(k=>quote(safe(r[k]))).join(','))];const u=URL.createObjectURL(new Blob(['\\ufeff'+lines.join('\\n')],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=u;a.download='roblox_analytics.csv';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)};\n$('#game').onchange=links;$('#metric').onchange=dims;$('#passes').onclick=()=>catalog(false);$('#privatePasses').onclick=()=>catalog(true);$('#query').onclick=()=>query(false);$('#all').onclick=()=>query(true);window.addEventListener('resize',draw);\n(async()=>{try{const d=await req('/api/creator-config');games=d.games;metrics=d.metrics;$('#game').innerHTML=games.map(g=>opt(g.id,g.name)).join('');$('#metric').innerHTML=Object.entries(metrics).map(([k,v])=>opt(k,v[0])).join('');links();dims();if(!d.configured)$('#message').textContent='Conexión privada pendiente: configura ROBLOX_ANALYTICS_KEY y CONTROL_PASSWORD en Render.'}catch(e){$('#message').textContent=e.message}})();\n</script></html>"
class Handler(BaseHTTPRequestHandler):
    def send(self,data,typ='application/json; charset=utf-8',status=200):
        if isinstance(data,str): data=data.encode('utf-8')
        self.send_response(status);self.send_header('Content-Type',typ);self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(data)));self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Frame-Options','DENY');self.end_headers();self.wfile.write(data)
    def do_GET(self):
        u=urllib.parse.urlsplit(self.path); q=urllib.parse.parse_qs(u.query)
        try:
            if u.path=='/health':return self.send('{"ok":true}')
            if u.path=='/':
                page=(ROOT/'index.html').read_text(encoding='utf-8').replace('<button id="refresh">','<a href="/creator">Audiencia y monetización V4</a><button id="refresh">')
                return self.send(page,'text/html; charset=utf-8')
            if u.path=='/creator':return self.send(CREATOR_PAGE,'text/html; charset=utf-8')
            if u.path=='/api/creator-config':
                return self.send(json.dumps({'games':GAMES,'metrics':METRICS,'configured':bool(os.environ.get('ROBLOX_ANALYTICS_KEY')) and len(os.environ.get('CONTROL_PASSWORD',''))>=16},ensure_ascii=False))
            if u.path in ('/api/analytics','/api/catalog'):
                priv=u.path=='/api/analytics' or q.get('private',['0'])[0]=='1'
                if priv and (not os.environ.get('ROBLOX_ANALYTICS_KEY') or len(os.environ.get('CONTROL_PASSWORD',''))<16):
                    return self.send(json.dumps({'error':'Configura la clave de lectura y contraseña privada en Render'}),status=503)
                if priv and not private_ok(self):
                    return self.send(json.dumps({'error':'Contraseña privada incorrecta'}),status=401)
                try:
                    uid=int(q['uid'][0])
                    result=passes(uid,priv) if u.path=='/api/catalog' else analytics(uid,q['metric'][0],int(q.get('days',['7'])[0]),q.get('gran',['OneDay'])[0],q.get('dimension',[''])[0])
                    return self.send(json.dumps(result,ensure_ascii=False))
                except urllib.error.HTTPError as e:
                    return self.send(json.dumps({'error':'Roblox HTTP '+str(e.code)+'. Comprueba los permisos, disponibilidad y límites de la API.'}),status=502)
                except (ValueError,KeyError) as e:
                    return self.send(json.dumps({'error':str(e)[:250]}),status=400)
                except Exception:
                    return self.send(json.dumps({'error':'Consulta de Roblox temporalmente no disponible'}),status=502)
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
