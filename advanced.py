import re, ipaddress, socket, http.client, ssl, time
from urllib.parse import urlsplit,urljoin
from contextlib import closing
from fastapi import Depends, Request, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
MAX=2*1024*1024

def fetch_public(url):
 for _ in range(5):
  p=urlsplit(url)
  if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (None,443): raise ValueError('HTTPS public requis')
  ips=socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)
  if not ips or any(not ipaddress.ip_address(x[4][0]).is_global for x in ips): raise ValueError('Adresse interdite')
  conn=http.client.HTTPSConnection(p.hostname,timeout=12,context=ssl.create_default_context())
  ip=ips[0][4][0]
  conn._create_connection=lambda address,timeout,source_address=None: socket.create_connection((ip,443),timeout,source_address)
  try:
   conn.request('GET',(p.path or '/')+('?' + p.query if p.query else ''),headers={'Accept-Encoding':'identity'})
   r=conn.getresponse()
   if r.status in (301,302,303,307,308): url=urljoin(url,r.getheader('Location','')); continue
   if r.status!=200: raise ValueError('HTTP distant')
   data=r.read(MAX+1)
   if len(data)>MAX: raise ValueError('Fichier trop grand')
   return url,data.decode('utf-8-sig')
  finally: conn.close()
 raise ValueError('Redirections excessives')

def parse(body,base=''):
 if not body.lstrip().startswith('#EXTM3U'): raise ValueError('M3U invalide')
 if any(x.startswith('#EXT-X-') for x in body.splitlines()): raise ValueError('Manifeste HLS : ajouter son URL comme chaîne, pas comme liste IPTV')
 entries=[]; meta=None
 for line in body.splitlines():
  line=line.strip()
  if line.startswith('#EXTINF:'):
   parts=re.split(r',(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)',line,maxsplit=1)
   meta=(parts[-1].strip(),dict(re.findall(r'([\w-]+)="([^"\r\n]*)"',parts[0]))) if len(parts)==2 else None
  elif line and not line.startswith('#') and meta:
   name,a=meta; meta=None; u=urljoin(base,line); p=urlsplit(u)
   if p.scheme in ('http','https') and p.hostname and not p.username and not p.password and name:
    entries.append((name,u,a.get('tvg-logo',''),a.get('group-title','Import'),a.get('tvg-id','')))
   if len(entries)>1000: raise ValueError('Maximum 1000 chaînes')
 if not entries: raise ValueError('Aucune chaîne valide')
 return entries

def setup(ns):
 db,app,admin,origin,page,esc=(ns[k] for k in ('db','app','admin','origin','page','esc'))
 with closing(db()) as c:
  c.executescript('CREATE TABLE IF NOT EXISTS extra_sources(cid INTEGER PRIMARY KEY,b2 TEXT,b3 TEXT); CREATE TABLE IF NOT EXISTS advanced_feeds(id INTEGER PRIMARY KEY AUTOINCREMENT,url TEXT,pid INTEGER,UNIQUE(url,pid)); CREATE TABLE IF NOT EXISTS advanced_items(fid INTEGER,name TEXT,cid INTEGER,PRIMARY KEY(fid,name)); CREATE TABLE IF NOT EXISTS main_secret(secret TEXT);'); c.commit()
 def import_entries(entries,pid,fid=None):
  with closing(db()) as c:
   if pid: ns['list_row'](c,pid)
   for name,u,logo,cat,tvg in entries:
    old=c.execute('SELECT cid FROM advanced_items WHERE fid=? AND name=?',(fid,name)).fetchone() if fid else None
    found=c.execute('SELECT id FROM channels WHERE name=? AND url=?',(name,u)).fetchone()
    if old and c.execute('SELECT 1 FROM channels WHERE id=?',(old[0],)).fetchone():
     cid=old[0]; c.execute('UPDATE channels SET url=?,logo=?,category=?,tvg=? WHERE id=?',(u,logo,cat,tvg,cid))
    elif found: cid=found[0]
    else:
     cid=c.execute('INSERT INTO channels(name,kind,url,backup,logo,category,tvg) VALUES(?,?,?,?,?,?,?)',(name,'direct',u,'',logo,cat,tvg)).lastrowid
     if fid: c.execute('INSERT OR REPLACE INTO advanced_items VALUES(?,?,?)',(fid,name,cid))
    if pid: ns['add_member'](c,pid,cid)
   c.commit()
 def sync():
  with closing(db()) as c: feeds=c.execute('SELECT * FROM advanced_feeds').fetchall()
  for f in feeds:
   try:
    base,body=fetch_public(f['url']); import_entries(parse(body,base),f['pid'],f['id'])
   except Exception: print('Import distant échoué',flush=True)
 @app.get('/advanced', response_class=HTMLResponse)
 def ui(pid:int=0,a=Depends(admin)):
  with closing(db()) as c:
   opts=''.join(f'<option value="{r[0]}" {"selected" if r[0]==pid else ""}>{esc(r[1])}</option>' for r in c.execute('SELECT id,name FROM playlists'))
   feeds=''.join(f'<form method="post" action="/advanced/remove/{r[0]}">Source #{r[0]} <button>Arrêter la synchronisation</button></form>' for r in c.execute('SELECT id FROM advanced_feeds'))
  return page(f'<h1>Import avancé</h1><a href="/">Accueil</a><form method="post" enctype="multipart/form-data"><label>Fichier M3U/M3U8<input type="file" name="file" accept=".m3u,.m3u8"></label><label>OU URL HTTPS<input name="url"></label><label>OU texte<textarea name="data"></textarea></label><select name="pid"><option value="0">Catalogue principal</option>{opts}</select><label><input type="checkbox" name="sync" value="yes">Synchroniser URL toutes les 5 minutes</label><button>Importer</button></form>{feeds}<form method="post" action="/advanced/rotate" onsubmit="return confirm(\'Invalider le lien principal ?\')"><button>Renouveler le jeton principal</button></form>')
 @app.post('/advanced')
 async def upload(request:Request,a=Depends(admin)):
  origin(request); form=await request.form(); u=str(form.get('url','')).strip(); data=str(form.get('data','')); f=form.get('file'); base=''
  try:
   pid=int(form.get('pid',0)); hasfile=bool(getattr(f,'filename',''))
   if sum(map(bool,(u,data.strip(),hasfile)))!=1: raise ValueError('Choisir une seule source')
   if hasfile:
    if not f.filename.lower().endswith(('.m3u','.m3u8')): raise ValueError('Extension invalide')
    data=(await f.read(MAX+1)).decode('utf-8-sig')
   if u:
    from starlette.concurrency import run_in_threadpool
    base,data=await run_in_threadpool(fetch_public,u)
   if len(data.encode())>MAX: raise ValueError('Fichier trop grand')
   entries=parse(data,base)
   if not (u and form.get('sync')=='yes'): import_entries(entries,pid)
   if u and form.get('sync')=='yes':
    with closing(db()) as c:
     c.execute('INSERT OR IGNORE INTO advanced_feeds(url,pid) VALUES(?,?)',(u,pid)); fid=c.execute('SELECT id FROM advanced_feeds WHERE url=? AND pid=?',(u,pid)).fetchone()[0]; c.commit()
    import_entries(entries,pid,fid)
   return RedirectResponse(ns['back'](pid) if pid else '/advanced',303)
  except (ValueError,OSError,UnicodeError): raise HTTPException(400,'Import refusé : vérifier format, taille et URL HTTPS publique')
 @app.post('/advanced/remove/{fid}')
 def remove(fid:int,request:Request,a=Depends(admin)):
  origin(request)
  with closing(db()) as c: c.execute('DELETE FROM advanced_feeds WHERE id=?',(fid,)); c.execute('DELETE FROM advanced_items WHERE fid=?',(fid,)); c.commit()
  return RedirectResponse('/advanced',303)
 @app.post('/advanced/rotate')
 def rotate(request:Request,a=Depends(admin)):
  origin(request); new=ns['secrets'].token_urlsafe(32)
  with closing(db()) as c: c.execute('DELETE FROM main_secret'); c.execute('INSERT INTO main_secret VALUES(?)',(new,)); c.commit()
  ns['TOKEN']=new
  return RedirectResponse('/',303)
 with closing(db()) as c:
  r=c.execute('SELECT secret FROM main_secret').fetchone()
  if r: ns['TOKEN']=r[0]
 return sync
