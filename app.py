import os, sqlite3, secrets, time, subprocess, threading, json, html, re
from contextlib import closing
from urllib.parse import urlsplit, urljoin
from urllib.request import urlopen, Request as URLRequest
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, Form, Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
app=FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
DB=os.environ.get('DB','channels.db'); BASE=os.environ['BASE_URL'].rstrip('/'); TOKEN=os.environ['PLAYLIST_TOKEN']; PASSWORD=os.environ['ADMIN_PASSWORD']; EPG=os.environ.get('EPG_URL','')
security=HTTPBasic(); cache={}; lock=threading.Lock(); slots=threading.BoundedSemaphore(2)
def db():
 c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row; return c
with closing(db()) as c:
 c.execute('CREATE TABLE IF NOT EXISTS channels(id INTEGER PRIMARY KEY,name TEXT,kind TEXT,url TEXT,backup TEXT,logo TEXT,category TEXT,tvg TEXT)'); 
 c.execute('CREATE TABLE IF NOT EXISTS feeds(url TEXT PRIMARY KEY)')
 c.execute('CREATE TABLE IF NOT EXISTS feed_items(feed TEXT, name TEXT, channel INTEGER, PRIMARY KEY(feed,name))')
 c.commit()
def admin(a:HTTPBasicCredentials=Depends(security)):
 if not (secrets.compare_digest(a.username.encode(),b'admin') and secrets.compare_digest(a.password.encode(),PASSWORD.encode())): raise HTTPException(401,headers={'WWW-Authenticate':'Basic'})
def token(t):
 if not secrets.compare_digest(t,TOKEN): raise HTTPException(403)
def valid(u):
 p=urlsplit(u); return p.scheme in ('https','http') and bool(p.hostname) and not p.username and not p.password and not any(x in u for x in '\r\n')
def rows():
 with closing(db()) as c: return [dict(r) for r in c.execute('SELECT * FROM channels ORDER BY id')]
def fetch(u, limit=262144):
 with urlopen(URLRequest(u,headers={'User-Agent':'IPTV-Manager/1.1'}),timeout=10) as resp:
  return resp.geturl(),resp.read(limit).decode('utf-8-sig',errors='replace')
def probe(u):
 # Only follow manifests for known HLS URLs; TS and other direct streams are not preloaded.
 if '.m3u8' not in urlsplit(u).path.lower(): return u,False
 final,body=fetch(u)
 if not body.startswith('#EXTM3U') or '#EXT-X-' not in body: raise ValueError('Not HLS')
 # Relative segments require the original manifest URL, not a cached body.
 return final,True
def resolve(r,force=False):
 key=r['id']; now=time.monotonic(); signature=(r['kind'],r['url'],r['backup'])
 with lock:
  old=cache.get(key)
  if old and len(old)>3 and old[3]==signature and old[0]>now and not force: return old[1]
 with slots:
  for u in (r['url'],r['backup']):
   if not u: continue
   try:
    if r['kind']=='direct' or u==r['backup']: out=u
    else:
     out=subprocess.check_output(['yt-dlp','--ignore-config','--js-runtimes','deno:/usr/local/bin/deno','--no-playlist','--no-warnings','--socket-timeout','10','-f','best[protocol^=m3u8]/best','-g','--',u],timeout=35,text=True,stderr=subprocess.DEVNULL).strip()
    if not valid(out) or '\n' in out: continue
    start=time.monotonic(); out,checked=probe(out)
    if not valid(out): continue
    status=('HLS accessible' if checked else 'URL résolue, lecture non vérifiée')+(' · secours' if u==r['backup'] else '')+f' · {int((time.monotonic()-start)*1000)} ms · '+datetime.now().strftime('%H:%M:%S')
    # Do not cache a signed redirect target: expiry and client binding are unknown.
    if r['kind']=='direct' or u==r['backup']: out=u
    with lock: cache[key]=(time.monotonic()+55,out,status,signature)
    return out
   except Exception: pass
 with lock:
  if old and len(old)>3 and old[3]==signature and old[0]>time.monotonic(): return old[1]
  cache[key]=(0,None,'Échec de résolution · '+datetime.now().strftime('%H:%M:%S'),signature)
 raise HTTPException(502,'Source indisponible')
def sync_feeds():
 with closing(db()) as c: feeds=[r[0] for r in c.execute('SELECT url FROM feeds')]
 for feed in feeds:
  try:
   _,body=fetch(feed,1048576)
   if not body.startswith('#EXTM3U') or '#EXT-X-' in body: continue
   name=None; entries={}
   for line in body.splitlines():
    line=line.strip()
    if line.startswith('#EXTINF:'): name=line.rsplit(',',1)[-1].strip()
    elif name and valid(line): entries[name]=line; name=None
   with closing(db()) as c:
    for name,u in list(entries.items())[:100]:
     item=c.execute('SELECT channel FROM feed_items WHERE feed=? AND name=?',(feed,name)).fetchone()
     if item and c.execute('SELECT 1 FROM channels WHERE id=?',(item[0],)).fetchone():
      c.execute('UPDATE channels SET url=? WHERE id=? AND url<>?',(u,item[0],u))
     elif not item:
      existing=c.execute('SELECT id FROM channels WHERE name=? AND url=?',(name,u)).fetchone()
      if existing: continue # never take ownership of manual channels
      cur=c.execute('INSERT INTO channels(name,kind,url,backup,logo,category,tvg) VALUES(?,?,?,?,?,?,?)',(name,'direct',u,'','','GitHub',''))
      c.execute('INSERT INTO feed_items VALUES(?,?,?)',(feed,name,cur.lastrowid))
    c.commit()
  except Exception as e: print('Feed sync failed:',type(e).__name__,flush=True)
def backup_db():
 folder=Path(DB).parent/'backups'; folder.mkdir(mode=0o700,exist_ok=True)
 target=folder/(datetime.now(timezone.utc).strftime('%Y-%m-%d')+'.db')
 if target.exists(): return
 temp=target.with_suffix('.tmp')
 with closing(db()) as src, closing(sqlite3.connect(temp)) as dst: src.backup(dst)
 temp.chmod(0o600); temp.replace(target)
 for f in sorted(folder.glob('????-??-??.db'))[:-14]: f.unlink()
def worker():
 next_sync=0
 with ThreadPoolExecutor(max_workers=2) as pool:
  while True:
   start=time.monotonic()
   try:
    backup_db()
    if start>=next_sync: sync_feeds(); next_sync=start+300
    def check(r):
     try: resolve(r,True)
     except Exception: pass
    list(pool.map(check,rows()))
   except Exception as e: print('Worker:',type(e).__name__,flush=True)
   time.sleep(max(1,60-(time.monotonic()-start)))
@app.on_event('startup')
def start_worker(): threading.Thread(target=worker,daemon=True).start()
@app.post('/feed')
def add_feed(request:Request,url:str=Form(...),a=Depends(admin)):
 origin(request)
 p=urlsplit(url)
 if p.scheme!='https' or p.netloc!='raw.githubusercontent.com' or not valid(url): raise HTTPException(400,'URL GitHub Raw requise')
 with closing(db()) as c: c.execute('INSERT OR IGNORE INTO feeds VALUES(?)',(url,)); c.commit()
 return RedirectResponse('/',303)
def esc(x): return html.escape(str(x),quote=True)
def attr(x): return str(x).replace('"','').replace('\r',' ').replace('\n',' ')
@app.get('/health')
def health(): return {'status':'ok'}
@app.get('/p/{t}/playlist.m3u')
def playlist(t:str):
 token(t); lines=['#EXTM3U'+(f' x-tvg-url="{attr(EPG)}"' if EPG else '')]
 for r in rows():
  lines += [f'#EXTINF:-1 tvg-id="{attr(r["tvg"])}" tvg-logo="{attr(r["logo"])}" group-title="{attr(r["category"])}",{attr(r["name"])}',f'{BASE}/p/{TOKEN}/play/{r["id"]}']
 return PlainTextResponse('\n'.join(lines)+'\n',media_type='application/x-mpegURL',headers={'Cache-Control':'no-store'})
@app.get('/p/{t}/play/{id}')
def play(t:str,id:int):
 token(t); r=next((r for r in rows() if r['id']==id),None)
 if not r: raise HTTPException(404)
 return RedirectResponse(resolve(r),302,headers={'Cache-Control':'no-store'})
@app.get('/',response_class=HTMLResponse)
def home(a=Depends(admin)):
 items=''
 for r in rows():
  status=cache.get(r['id'],(0,None,'Non testé'))[2]
  items+=f'<tr><td>{esc(r["name"])}</td><td>{esc(r["kind"])}</td><td>{esc(status)}</td><td><a href="/edit/{r["id"]}">Modifier</a> <form method="post" action="/test/{r["id"]}"><button>Tester</button></form><form method="post" action="/delete/{r["id"]}"><button>Supprimer</button></form></td></tr>'
 return page(f'<h1>IPTV Manager Pro V1.1</h1><p>Surveillance : 60 s · GitHub : 300 s</p><form method="post" action="/feed"><label>Playlist GitHub Raw<input name="url" required></label><button>Synchroniser automatiquement</button></form><p>{len(rows())} chaînes</p><p>Playlist : <a href="/p/{TOKEN}/playlist.m3u">{esc(BASE)}/p/{TOKEN}/playlist.m3u</a></p><a href="/edit/0">Ajouter une chaîne</a> · <a href="/export">Sauvegarde JSON</a><table><tr><th>Chaîne</th><th>Type</th><th>État</th><th>Actions</th></tr>{items}</table><h2>Importer M3U</h2><form method="post" action="/import"><textarea name="data" required></textarea><button>Importer les flux directs</button></form>')
def page(body): return '<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{font:16px system-ui;max-width:960px;margin:30px auto;padding:15px;background:#f4f6fa;color:#17243b}table{width:100%;background:white;margin:20px 0}td,th{padding:10px;text-align:left}td form{display:inline}input,select,textarea,button{padding:10px;margin:5px;max-width:95%}label{display:block}input,textarea{width:90%}a{color:#1456a0}</style>'+body+'</html>'
@app.get('/edit/{id}',response_class=HTMLResponse)
def edit(id:int,a=Depends(admin)):
 r=next((r for r in rows() if r['id']==id),{})
 fields=''.join(f'<label>{label}<input name="{k}" value="{esc(r.get(k,""))}" {"required" if k in ("name","url") else ""}></label>' for k,label in [('name','Nom'),('url','Source autorisée'),('backup','Secours direct'),('logo','Logo URL'),('category','Catégorie'),('tvg','Identifiant EPG')])
 opts=''.join(f'<option value="{k}" {"selected" if r.get("kind")==k else ""}>{v}</option>' for k,v in [('direct','Flux direct HLS / TS'),('web','Page YouTube / Dailymotion / Web')])
 return page(f'<h1>Chaîne</h1><form method="post" action="/save/{id}">{fields}<select name="kind">{opts}</select><button>Enregistrer</button></form><a href="/">Retour</a>')
def origin(req):
 if req.headers.get('origin')!=BASE: raise HTTPException(403,'Origine invalide')
@app.post('/save/{id}')
def save(id:int,request:Request,name:str=Form(...),url:str=Form(...),kind:str=Form(...),backup:str=Form(''),logo:str=Form(''),category:str=Form(''),tvg:str=Form(''),a=Depends(admin)):
 origin(request)
 if kind not in ('direct','web') or not valid(url) or (backup and not valid(backup)): raise HTTPException(400,'URL invalide')
 with closing(db()) as c:
  vals=(name,kind,url,backup,logo,category,tvg)
  if id: c.execute('UPDATE channels SET name=?,kind=?,url=?,backup=?,logo=?,category=?,tvg=? WHERE id=?',vals+(id,))
  else: c.execute('INSERT INTO channels(name,kind,url,backup,logo,category,tvg) VALUES(?,?,?,?,?,?,?)',vals)
  c.commit()
 with lock: cache.pop(id,None)
 return RedirectResponse('/',303)
@app.post('/delete/{id}')
def delete(id:int,request:Request,a=Depends(admin)):
 origin(request)
 with closing(db()) as c: c.execute('DELETE FROM channels WHERE id=?',(id,)); c.commit()
 with lock: cache.pop(id,None)
 return RedirectResponse('/',303)
@app.post('/test/{id}')
def test(id:int,request:Request,a=Depends(admin)):
 origin(request); r=next((r for r in rows() if r['id']==id),None)
 if not r: raise HTTPException(404)
 try: resolve(r,True)
 except HTTPException: pass
 return RedirectResponse('/',303)
@app.get('/export')
def export(a=Depends(admin)): return rows()
@app.post('/import')
def imp(request:Request,data:str=Form(...),a=Depends(admin)):
 origin(request); name=''; entries=[]
 for line in data.splitlines():
  line=line.strip()
  if line.startswith('#EXTINF:'): name=line.rsplit(',',1)[-1]
  elif valid(line) and name: entries.append((name,'direct',line,'','','Import','')); name=''
 with closing(db()) as c: c.executemany('INSERT INTO channels(name,kind,url,backup,logo,category,tvg) VALUES(?,?,?,?,?,?,?)',entries[:100]); c.commit()
 return RedirectResponse('/',303)
