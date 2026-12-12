"""On-demand MPEG-TS remux, for authorized clear streams only."""
import os, time, threading, subprocess, tempfile, sqlite3, re, signal
from contextlib import closing
from fastapi import HTTPException
from fastapi.responses import StreamingResponse, RedirectResponse, HTMLResponse
from urllib.parse import urlsplit

def setup(ns):
 db,app,admin,origin,page,esc = (ns[k] for k in ('db','app','admin','origin','page','esc'))
 from fastapi import Depends, Form, Request
 # FastAPI resolves annotations in module globals.
 globals()['Request']=Request
 with closing(db()) as c:
  c.executescript('CREATE TABLE IF NOT EXISTS connections(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT,kind TEXT,host TEXT,port INTEGER,username TEXT,password TEXT); CREATE TABLE IF NOT EXISTS relay_channels(cid INTEGER PRIMARY KEY,mode TEXT,proxy INTEGER); CREATE TABLE IF NOT EXISTS traffic(day TEXT PRIMARY KEY,bytes INTEGER NOT NULL);'); c.commit()
 gate=threading.BoundedSemaphore(4); guard=threading.Lock(); active=[0]; recent=[0, time.monotonic(),0]
 def config(cid):
  with closing(db()) as c:
   r=c.execute('SELECT mode,proxy FROM relay_channels WHERE cid=?',(cid,)).fetchone()
   p=c.execute('SELECT * FROM connections WHERE id=?',(r['proxy'],)).fetchone() if r and r['proxy'] else None
  return (r['mode'] if r else 'direct',dict(p) if p else None)
 def prefix(p):
  if not p: return [],None
  f=tempfile.NamedTemporaryFile(mode='w',prefix='iptv-proxy-',delete=False)
  try:
   f.write('strict_chain\nproxy_dns\ntcp_read_time_out 15000\ntcp_connect_time_out 8000\n[ProxyList]\n'+f"{p['kind']} {p['host']} {p['port']} {p['username']} {p['password']}\n"); f.close()
   return ['proxychains4','-q','-f',f.name],f.name
  except BaseException:
   f.close(); os.unlink(f.name); raise
 def deliver(r):
  mode,p=config(r['id'])
  if mode=='direct': return RedirectResponse(ns['resolve'](r),302,headers={'Cache-Control':'no-store'})
  if mode=='proxy' and not p: raise HTTPException(503,'Proxy absent')
  if r['kind']!='direct': raise HTTPException(400,'Relais réservé aux URL directes autorisées')
  if not gate.acquire(False): raise HTTPException(503,'Limite de 4 relais simultanés')
  with guard: active[0]+=1
  def stream():
   proc=None; path=None; count=0; last=time.monotonic()
   def flush():
    nonlocal count,last
    if count:
     with closing(db()) as c:
      c.execute("INSERT INTO traffic VALUES(date('now'),?) ON CONFLICT(day) DO UPDATE SET bytes=bytes+excluded.bytes",(count,)); c.commit()
     count=0
    last=time.monotonic()
   try:
    cmd,path=prefix(p if mode=='proxy' else None)
    for u in (r['url'],r['backup'],*ns['extra'](r['id'])):
     if not u or not ns['valid'](u): continue
     proc=subprocess.Popen(cmd+['ffmpeg','-nostdin','-hide_banner','-loglevel','quiet','-rw_timeout','15000000','-protocol_whitelist','http,https,tcp,tls,crypto','-i',u,'-map','0:v:0?','-map','0:a:0?','-c','copy','-f','mpegts','pipe:1'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True)
     import select
     started=False
     while True:
      if not select.select([proc.stdout],[],[],20)[0]: break
      chunk=os.read(proc.stdout.fileno(),65536)
      if not chunk: break
      started=True; count+=len(chunk)
      with guard:
       recent[0]+=len(chunk); now=time.monotonic()
       if now-recent[1]>=5: recent[2]=recent[0]*8/(now-recent[1]); recent[0]=0; recent[1]=now
      if time.monotonic()-last>=10: flush()
      yield chunk
     stop(proc); proc=None
     if started: break
   finally:
    try:
     if proc: stop(proc)
     if path: os.unlink(path)
     flush()
    finally:
     with guard: active[0]-=1
     gate.release()
  return StreamingResponse(stream(),media_type='video/mp2t',headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})
 def stop(proc):
  if proc.poll() is None:
   try: os.killpg(proc.pid,signal.SIGTERM); proc.wait(timeout=2)
   except subprocess.TimeoutExpired: os.killpg(proc.pid,signal.SIGKILL); proc.wait()
   except ProcessLookupError: pass
  if proc.stdout: proc.stdout.close()
 @app.get('/connections', response_class=HTMLResponse)
 def connections(a=Depends(admin)):
  with closing(db()) as c:
   pp=c.execute('SELECT id,name,kind,host,port FROM connections').fetchall(); today=c.execute("SELECT COALESCE(SUM(bytes),0) FROM traffic WHERE day=date('now')").fetchone()[0]; month=c.execute("SELECT COALESCE(SUM(bytes),0) FROM traffic WHERE day>=date('now','start of month')").fetchone()[0]
  items=''.join(f'<p>{esc(p[1])} · {esc(p[2])} · {esc(p[3])}:{p[4]} <form method="post" action="/connections/{p[0]}/test"><button>Tester IP</button></form></p>' for p in pp)
  return page(f'<h1>Connexions et trafic</h1><a href="/">Retour</a><p>Relais actifs : {active[0]}/4 · Débit récent : {(recent[2] if active[0] and time.monotonic()-recent[1]<15 else 0)/1e6:.2f} Mbit/s · Aujourd’hui : {today/1e9:.3f} Go · Mois : {month/1e9:.3f} Go</p>{items}<form method="post" action="/connections/add"><input name="name" placeholder="Nom" required><select name="kind"><option>http</option><option>socks5</option></select><input name="host" placeholder="IPv4 du proxy" required><input name="port" type="number" required><input name="username" placeholder="Utilisateur"><input name="password" type="password" placeholder="Mot de passe"><button>Ajouter</button></form>')
 @app.post('/connections/add')
 def add(request:Request,name:str=Form(...),kind:str=Form(...),host:str=Form(...),port:int=Form(...),username:str=Form(''),password:str=Form(''),a=Depends(admin)):
  origin(request)
  import ipaddress
  try: ip=ipaddress.IPv4Address(host); assert ip.is_global
  except (ValueError,AssertionError): raise HTTPException(400,'IPv4 publique requise')
  if kind not in ('http','socks5') or not 1<=port<=65535 or any(re.search(r'\s|#',x) for x in (username,password)) or bool(username)!=bool(password): raise HTTPException(400,'Paramètres invalides')
  with closing(db()) as c:
   c.execute('INSERT INTO connections(name,kind,host,port,username,password) VALUES(?,?,?,?,?,?)',(name,kind,host,port,username,password)); c.commit()
  return RedirectResponse('/connections',303)
 @app.post('/connections/{pid}/test', response_class=HTMLResponse)
 def test(pid:int,request:Request,a=Depends(admin)):
  origin(request)
  with closing(db()) as c: p=c.execute('SELECT * FROM connections WHERE id=?',(pid,)).fetchone()
  if not p: raise HTTPException(404)
  cmd,path=prefix(dict(p)); start=time.monotonic()
  try:
   result=subprocess.check_output(cmd+['curl','-4','-fsS','--max-time','15','https://ipinfo.io/json'],stderr=subprocess.DEVNULL,text=True)
   return page(f'<p>{time.monotonic()-start:.2f} s</p><pre>{esc(result)}</pre><a href="/connections">Retour</a>')
  except Exception: raise HTTPException(502,'Test proxy échoué')
  finally: os.unlink(path)
 @app.get('/connection/{cid}', response_class=HTMLResponse)
 def channel(cid:int,pid:int=0,a=Depends(admin)):
  mode,p=config(cid)
  with closing(db()) as c: pp=c.execute('SELECT id,name FROM connections').fetchall()
  opts=''.join(f'<option value="{x[0]}" '+('selected' if p and p['id']==x[0] else '')+f'>{esc(x[1])}</option>' for x in pp)
  modes=''.join(f'<option value="{x}" '+('selected' if mode==x else '')+f'>{label}</option>' for x,label in [('direct','Direct'),('vps','Relais VPS'),('proxy','Proxy externe')])
  return page(f'<h1>Connexion chaîne {cid}</h1><form method="post" action="/connection/{cid}?pid={pid}"><select name="mode">{modes}</select><select name="proxy"><option value="0">Aucun</option>{opts}</select><label><input type="checkbox" name="authorized" value="yes">Je dispose des droits de retransmission</label><button>Enregistrer</button></form><a href="{ns["back"](pid)}">Retour</a>')
 @app.post('/connection/{cid}')
 def assign(cid:int,request:Request,mode:str=Form(...),proxy:int=Form(0),authorized:str=Form(''),pid:int=0,a=Depends(admin)):
  origin(request)
  with closing(db()) as c:
   r=c.execute('SELECT kind FROM channels WHERE id=?',(cid,)).fetchone()
   if not r: raise HTTPException(404)
   if mode not in ('direct','vps','proxy') or (mode!='direct' and (authorized!='yes' or r[0]!='direct')): raise HTTPException(400,'Source directe et autorisation requises')
   if mode=='proxy' and not c.execute('SELECT 1 FROM connections WHERE id=?',(proxy,)).fetchone(): raise HTTPException(400,'Proxy requis')
   c.execute('INSERT OR REPLACE INTO relay_channels VALUES(?,?,?)',(cid,mode,proxy if mode=='proxy' else None)); c.commit()
  return RedirectResponse(ns['back'](pid),303)
 return deliver
