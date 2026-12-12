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
 c.execute('CREATE TABLE IF NOT EXISTS playlists(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,secret TEXT UNIQUE NOT NULL,enabled INTEGER NOT NULL DEFAULT 1)')
 c.execute('CREATE TABLE IF NOT EXISTS members(pid INTEGER,cid INTEGER,position INTEGER,PRIMARY KEY(pid,cid))')
 c.execute('CREATE TABLE IF NOT EXISTS playlist_feeds(pid INTEGER,feed TEXT,PRIMARY KEY(pid,feed))')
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
 key=r['id']; now=time.monotonic(); signature=(r['kind'],r['url'],r['backup'],*extra(r['id']))
 with lock:
  old=cache.get(key)
  if old and len(old)>3 and old[3]==signature and old[0]>now and not force: return old[1]
 with slots:
  for u in (r['url'],r['backup'],*extra(r['id'])):
   if not u: continue
   try:
    if r['kind']=='direct' or u!=r['url']: out=u
    else:
     out=subprocess.check_output(['yt-dlp','--ignore-config','--js-runtimes','deno:/usr/local/bin/deno','--no-playlist','--no-warnings','--socket-timeout','10','-f','best[protocol^=m3u8]/best','-g','--',u],timeout=35,text=True,stderr=subprocess.DEVNULL).strip()
    if not valid(out) or '\n' in out: continue
    start=time.monotonic(); out,checked=probe(out)
    if not valid(out): continue
    status=('HLS accessible' if checked else 'URL résolue, lecture non vérifiée')+(' · secours' if u!=r['url'] else '')+f' · {int((time.monotonic()-start)*1000)} ms · '+datetime.now().strftime('%H:%M:%S')
    # Do not cache a signed redirect target: expiry and client binding are unknown.
    if r['kind']=='direct' or u!=r['url']: out=u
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
    for name,u in list(entries.items())[:100]:
     item=c.execute('SELECT channel FROM feed_items WHERE feed=? AND name=?',(feed,name)).fetchone()
     cid=item[0] if item else None
     if not cid or not c.execute('SELECT 1 FROM channels WHERE id=?',(cid,)).fetchone():
      found=c.execute('SELECT id FROM channels WHERE name=? AND url=?',(name,u)).fetchone()
      if not found: continue
      cid=found[0]
     for (pid,) in c.execute('SELECT pid FROM playlist_feeds WHERE feed=?',(feed,)).fetchall():
      add_member(c,pid,cid)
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
    if start>=next_sync: sync_feeds(); sync_advanced(); next_sync=start+300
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
 return deliver(r)
@app.get('/',response_class=HTMLResponse)
def home(a=Depends(admin)):
 return page('<h1>IPTV Manager Pro V1.5</h1><p><a href="/lists">Choisir une playlist</a> · <a href="/lists#creation">+ Créer une playlist</a> · <a href="/catalogue">Catalogue principal</a> · <a href="/connections">Connexions et trafic</a> · <a href="/advanced">Import avancé</a> · <a href="/export">Sauvegarde JSON</a></p><p>Sélectionnez une playlist pour afficher ses chaînes.</p>')
@app.get('/catalogue',response_class=HTMLResponse)
def catalogue(a=Depends(admin)):
 items=''
 for r in rows():
  status=cache.get(r['id'],(0,None,'Non testé'))[2]
  items+=f'<tr><td>{esc(r["name"])}</td><td>{esc(r["kind"])}</td><td>{esc(status)}</td><td><a href="/connection/{r["id"]}">Connexion</a> <a href="/edit/{r["id"]}">Modifier</a> <form method="post" action="/test/{r["id"]}"><button>Tester</button></form><form method="post" action="/delete/{r["id"]}"><button>Supprimer</button></form></td></tr>'
 return page(f'<h1>IPTV Manager Pro V1.5</h1><p><a href="/lists">Gérer les playlists</a> · <a href="/lists#creation">+ Créer une playlist</a> · <a href="/connections">Connexions et trafic</a></p><p>Surveillance : 60 s · GitHub : 300 s</p><form method="post" action="/feed"><label>Playlist GitHub Raw<input name="url" required></label><button>Synchroniser automatiquement</button></form><p>{len(rows())} chaînes</p><p>Playlist : <a href="/p/{TOKEN}/playlist.m3u">{esc(BASE)}/p/{TOKEN}/playlist.m3u</a></p><a href="/edit/0">Ajouter une chaîne</a> · <a href="/export">Sauvegarde JSON</a><table><tr><th>Chaîne</th><th>Type</th><th>État</th><th>Actions</th></tr>{items}</table><h2><a href="/advanced">Import avancé et sécurité</a></h2><h2>Importer M3U</h2><form method="post" action="/import"><textarea name="data" required></textarea><button>Importer les flux directs</button></form>')
def page(body): return '<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{font:16px system-ui;max-width:960px;margin:30px auto;padding:15px;background:#f4f6fa;color:#17243b}table{width:100%;background:white;margin:20px 0}td,th{padding:10px;text-align:left}td form{display:inline}input,select,textarea,button{padding:10px;margin:5px;max-width:95%}label{display:block}input,textarea{width:90%}a{color:#1456a0}</style>'+body+'</html>'
@app.get('/edit/{id}',response_class=HTMLResponse)
def edit(id:int,pid:int=0,a=Depends(admin)):
 r=next((r for r in rows() if r['id']==id),{})
 b2,b3=extra(id)
 fields=''.join(f'<label>{label}<input name="{k}" value="{esc(r.get(k,""))}" {"required" if k in ("name","url") else ""}></label>' for k,label in [('name','Nom'),('url','Source autorisée'),('backup','Secours direct'),('logo','Logo URL'),('category','Catégorie'),('tvg','Identifiant EPG')])
 opts=''.join(f'<option value="{k}" {"selected" if r.get("kind")==k else ""}>{v}</option>' for k,v in [('direct','Flux direct HLS / TS'),('web','Page YouTube / Dailymotion / Web')])
 return page(f'<h1>Chaîne</h1><form method="post" action="/save/{id}?pid={pid}">{fields}<div id="extras"><label {"" if b2 else "hidden"}>Secours 2<input name="b2" value="{esc(b2)}"></label><label {"" if b3 else "hidden"}>Secours 3<input name="b3" value="{esc(b3)}"></label></div><button type="button" onclick="let e=document.querySelector(&quot;#extras label[hidden]&quot;);if(e)e.hidden=false">+ Ajouter un secours</button><select name="kind">{opts}</select><button>Enregistrer</button></form><a href="{back(pid)}">Retour</a>')
def back(pid): return f'/lists/{pid}' if pid else '/catalogue'
def origin(req):
 if req.headers.get('origin')!=BASE: raise HTTPException(403,'Origine invalide')
@app.post('/save/{id}')
def save(id:int,request:Request,name:str=Form(...),url:str=Form(...),kind:str=Form(...),backup:str=Form(''),b2:str=Form(''),b3:str=Form(''),logo:str=Form(''),category:str=Form(''),tvg:str=Form(''),pid:int=0,a=Depends(admin)):
 origin(request)
 if kind not in ('direct','web') or not valid(url) or any(u and not valid(u) for u in (backup,b2,b3)): raise HTTPException(400,'URL invalide')
 with closing(db()) as c:
  if pid: list_row(c,pid)
  vals=(name,kind,url,backup,logo,category,tvg)
  if id and not c.execute('SELECT 1 FROM channels WHERE id=?',(id,)).fetchone(): raise HTTPException(404)
  if id: c.execute('UPDATE channels SET name=?,kind=?,url=?,backup=?,logo=?,category=?,tvg=? WHERE id=?',vals+(id,))
  else: id=c.execute('INSERT INTO channels(name,kind,url,backup,logo,category,tvg) VALUES(?,?,?,?,?,?,?)',vals).lastrowid
  if pid: add_member(c,pid,id)
  c.execute('INSERT OR REPLACE INTO extra_sources VALUES(?,?,?)',(id,b2,b3)); c.commit()
 with lock: cache.pop(id,None)
 return RedirectResponse(back(pid),303)
@app.post('/delete/{id}')
def delete(id:int,request:Request,a=Depends(admin)):
 origin(request)
 with closing(db()) as c: c.execute('DELETE FROM extra_sources WHERE cid=?',(id,)); c.execute('DELETE FROM advanced_items WHERE cid=?',(id,)); c.execute('DELETE FROM members WHERE cid=?',(id,)); c.execute('DELETE FROM feed_items WHERE channel=?',(id,)); c.execute('DELETE FROM relay_channels WHERE cid=?',(id,)); c.execute('DELETE FROM channels WHERE id=?',(id,)); c.commit()
 with lock: cache.pop(id,None)
 return RedirectResponse('/',303)
@app.post('/test/{id}')
def test(id:int,request:Request,pid:int=0,a=Depends(admin)):
 origin(request); r=next((r for r in rows() if r['id']==id),None)
 if not r: raise HTTPException(404)
 try: resolve(r,True)
 except HTTPException: pass
 return RedirectResponse(back(pid),303)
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

# Multi-playlists: independent credentials, shared channel catalogue.
def add_member(c,pid,cid):
 c.execute('INSERT OR IGNORE INTO members SELECT ?,?,COALESCE(MAX(position),0)+1 FROM members WHERE pid=?',(pid,cid,pid))
def list_row(c,pid):
 r=c.execute('SELECT * FROM playlists WHERE id=?',(pid,)).fetchone()
 if not r: raise HTTPException(404)
 return r
def private_list(c,key):
 r=c.execute('SELECT * FROM playlists WHERE secret=? AND enabled=1',(key,)).fetchone()
 if not r: raise HTTPException(403)
 return r
@app.get('/l/{key}/playlist.m3u')
def custom_playlist(key:str):
 with closing(db()) as c:
  p=private_list(c,key)
  rr=c.execute('SELECT channels.* FROM channels JOIN members ON channels.id=members.cid WHERE members.pid=? ORDER BY members.position,channels.id',(p['id'],)).fetchall()
  lines=['#EXTM3U'+(f' x-tvg-url="{attr(EPG)}"' if EPG else '')]
  for r in rr:
   lines += [f'#EXTINF:-1 tvg-id="{attr(r["tvg"])}" tvg-logo="{attr(r["logo"])}" group-title="{attr(r["category"])}",{attr(r["name"])}',f'{BASE}/l/{key}/play/{r["id"]}']
 return PlainTextResponse('\n'.join(lines)+'\n',media_type='application/x-mpegURL',headers={'Cache-Control':'no-store'})
@app.get('/l/{key}/play/{cid}')
def custom_play(key:str,cid:int):
 with closing(db()) as c:
  p=private_list(c,key)
  r=c.execute('SELECT channels.* FROM channels JOIN members ON channels.id=members.cid WHERE members.pid=? AND channels.id=?',(p['id'],cid)).fetchone()
  if not r: raise HTTPException(404)
 return deliver(dict(r))
@app.get('/lists',response_class=HTMLResponse)
def lists(a=Depends(admin)):
 with closing(db()) as c:
  rr=c.execute('SELECT p.*, (SELECT COUNT(*) FROM members WHERE pid=p.id) AS n FROM playlists p ORDER BY id').fetchall()
 body='<h1>Playlists personnalisées</h1><a href="/">Accueil</a><form id="creation" method="post" action="/lists/create"><input name="name" required maxlength="100" placeholder="Nom de la playlist"><button>+ Créer une playlist vide</button></form><p>Aucune chaîne ajoutée automatiquement.</p>'
 for r in rr:
  link=f'{BASE}/l/{r["secret"]}/playlist.m3u'
  body+=f'<p><a href="/lists/{r["id"]}">{esc(r["name"])}</a> · {r["n"]} chaînes · {"Active" if r["enabled"] else "Inactive"}<br><input readonly value="{esc(link)}"><button type="button" onclick="navigator.clipboard.writeText(this.previousElementSibling.value)">Copier</button></p>'
 return page(body)
@app.post('/lists/create')
def create_list(request:Request,name:str=Form(...),a=Depends(admin)):
 origin(request); name=name.strip()
 if not name or len(name)>100: raise HTTPException(400)
 with closing(db()) as c:
  cur=c.execute('INSERT INTO playlists(name,secret) VALUES(?,?)',(name,secrets.token_urlsafe(32))); pid=cur.lastrowid; c.commit()
 return RedirectResponse(f'/lists/{pid}',303)
@app.get('/lists/{pid}',response_class=HTMLResponse)
def edit_list(pid:int,a=Depends(admin)):
 with closing(db()) as c:
  p=list_row(c,pid); mm={r[0]:r[1] for r in c.execute('SELECT cid,position FROM members WHERE pid=?',(pid,))}; feeds=c.execute('SELECT feed FROM playlist_feeds WHERE pid=?',(pid,)).fetchall()
 rr=sorted(rows(),key=lambda r:(mm.get(r['id'],10**9),r['id']))
 included=[r for r in rr if r['id'] in mm]; available=[r for r in rr if r['id'] not in mm]
 from browser import controls
 body=f'<h1>{esc(p["name"])}</h1><a href="/lists">Retour</a><p>{len(included)} chaîne(s) dans cette playlist.</p><a href="/advanced?pid={pid}">Importer des chaînes</a> · <a href="/edit/0?pid={pid}">+ Ajouter une chaîne</a><p>Lien privé : <input readonly value="{esc(BASE)}/l/{esc(p["secret"])}/playlist.m3u"></p><form method="post" action="/lists/{pid}/save"><label>Nom<input name="name" required maxlength="100" value="{esc(p["name"])}"></label><label><input style="width:auto" type="checkbox" name="enabled" value="1" {"checked" if p["enabled"] else ""}>Active</label><table><tr><th>Inclure</th><th>Chaîne</th><th>Catégorie</th><th>Ordre</th><th>État</th><th>Actions</th></tr>'
 body=body.replace("<table>",controls(pid,included)+'<table id="channel-table">',1)
 for i,r in enumerate(included):
  cid=r['id']; body+=f'<tr data-channel="{esc(r["name"])}" data-category="{esc(r["category"] or "Sans catégorie")}"><td><input style="width:auto" type="checkbox" name="cid" value="{cid}" {"checked" if cid in mm else ""}></td><td>{esc(r["name"])}</td><td>{esc(r["category"])}</td><td><input type="number" min="0" max="999999" name="pos_{cid}" value="{mm.get(cid,i+1)}"></td><td>{esc(cache.get(cid,(0,None,"Non testé"))[2])}</td><td><button formmethod="post" formaction="/test/{cid}?pid={pid}">TESTER</button> <a href="/browse/preview/{pid}/{cid}">Lire</a> <a href="/edit/{cid}?pid={pid}">Modifier</a> <a href="/connection/{cid}?pid={pid}">Connexion</a> <button formmethod="post" formaction="/lists/{pid}/remove/{cid}" onclick="return confirm(&quot;Retirer cette chaîne de la playlist ?&quot;)">Supprimer</button></td></tr>'
 if not included: body+='<tr><td colspan="6">Playlist vide — aucune chaîne.</td></tr>'
 body+='</table><details><summary>+ Ajouter des chaînes du catalogue (facultatif)</summary><table><tr><th>Inclure</th><th>Chaîne</th><th>Catégorie</th><th>Ordre</th></tr>'
 for i,r in enumerate(available):
  cid=r['id']; body+=f'<tr><td><input style="width:auto" type="checkbox" name="cid" value="{cid}"></td><td>{esc(r["name"])}</td><td>{esc(r["category"])}</td><td><input type="number" min="0" max="999999" name="pos_{cid}" value="{len(included)+i+1}"></td></tr>'
 body+='</table></details>'
 body+=f'<button>Enregistrer</button></form><form method="post" action="/lists/{pid}/category"><select name="category">'+''.join(f'<option>{esc(cat)}</option>' for cat in sorted({r['category'] for r in rr if r['category']}))+f'</select><button>Ajouter toute la catégorie</button></form><h2>Sources GitHub</h2><form method="post" action="/lists/{pid}/feed"><input name="url" required placeholder="https://raw.githubusercontent.com/..."><button>Associer</button></form>'
 for (f,) in feeds: body+=f'<form method="post" action="/lists/{pid}/unfeed"><input type="hidden" name="url" value="{esc(f)}">{esc(f)} <button>Dissocier</button></form>'
 for action,label in [('rotate','Renouveler le jeton'),('delete','Supprimer la playlist')]: body+=f'<form method="post" action="/lists/{pid}/{action}" onsubmit="return confirm(&quot;Confirmer cette action ?&quot;)"><button>{label}</button></form>'
 return page(body)
@app.post('/lists/{pid}/remove/{cid}')
def remove_member(pid:int,cid:int,request:Request,a=Depends(admin)):
 origin(request)
 with closing(db()) as c:
  list_row(c,pid); c.execute('DELETE FROM members WHERE pid=? AND cid=?',(pid,cid)); c.commit()
 return RedirectResponse(back(pid),303)
@app.post('/lists/{pid}/save')
async def save_list(pid:int,request:Request,a=Depends(admin)):
 origin(request); form=await request.form(); name=str(form.get('name','')).strip()
 if not name or len(name)>100: raise HTTPException(400)
 with closing(db()) as c:
  list_row(c,pid); c.execute('UPDATE playlists SET name=?,enabled=? WHERE id=?',(name,int(form.get('enabled')=='1'),pid)); c.execute('DELETE FROM members WHERE pid=?',(pid,))
  for v in set(form.getlist('cid')):
   try: cid=int(v); pos=max(0,min(999999,int(form.get(f'pos_{cid}',0))))
   except (ValueError,TypeError): raise HTTPException(400)
   if c.execute('SELECT 1 FROM channels WHERE id=?',(cid,)).fetchone(): c.execute('INSERT INTO members VALUES(?,?,?)',(pid,cid,pos))
  c.commit()
 return RedirectResponse(f'/lists/{pid}',303)
@app.post('/lists/{pid}/category')
def category_list(pid:int,request:Request,category:str=Form(...),a=Depends(admin)):
 origin(request)
 with closing(db()) as c:
  list_row(c,pid)
  for (cid,) in c.execute('SELECT id FROM channels WHERE category=? ORDER BY id',(category,)).fetchall(): add_member(c,pid,cid)
  c.commit()
 return RedirectResponse(f'/lists/{pid}',303)
@app.post('/lists/{pid}/feed')
def attach_feed(pid:int,request:Request,url:str=Form(...),a=Depends(admin)):
 origin(request); p=urlsplit(url)
 if p.scheme!='https' or p.netloc!='raw.githubusercontent.com' or not valid(url): raise HTTPException(400,'URL GitHub Raw requise')
 with closing(db()) as c:
  list_row(c,pid); c.execute('INSERT OR IGNORE INTO feeds VALUES(?)',(url,)); c.execute('INSERT OR IGNORE INTO playlist_feeds VALUES(?,?)',(pid,url)); c.commit()
 return RedirectResponse(f'/lists/{pid}',303)
@app.post('/lists/{pid}/unfeed')
def detach_feed(pid:int,request:Request,url:str=Form(...),a=Depends(admin)):
 origin(request)
 with closing(db()) as c: list_row(c,pid); c.execute('DELETE FROM playlist_feeds WHERE pid=? AND feed=?',(pid,url)); c.commit()
 return RedirectResponse(f'/lists/{pid}',303)
@app.post('/lists/{pid}/rotate')
def rotate_list(pid:int,request:Request,a=Depends(admin)):
 origin(request)
 with closing(db()) as c: list_row(c,pid); c.execute('UPDATE playlists SET secret=? WHERE id=?',(secrets.token_urlsafe(32),pid)); c.commit()
 return RedirectResponse('/lists',303)
@app.post('/lists/{pid}/delete')
def delete_list(pid:int,request:Request,a=Depends(admin)):
 origin(request)
 with closing(db()) as c:
  list_row(c,pid)
  for table in ('members','playlist_feeds'): c.execute(f'DELETE FROM {table} WHERE pid=?',(pid,))
  c.execute('DELETE FROM advanced_items WHERE fid IN (SELECT id FROM advanced_feeds WHERE pid=?)',(pid,)); c.execute('DELETE FROM advanced_feeds WHERE pid=?',(pid,)); c.execute('DELETE FROM playlists WHERE id=?',(pid,)); c.commit()
 return RedirectResponse('/lists',303)

from relay import setup
deliver=setup(globals())

from advanced import setup as setup_advanced
sync_advanced=setup_advanced(globals())
def extra(cid):
 with closing(db()) as c:
  r=c.execute("SELECT b2,b3 FROM extra_sources WHERE cid=?",(cid,)).fetchone()
  return tuple(r) if r else ("","")

from browser import setup as setup_browser
setup_browser(globals())
