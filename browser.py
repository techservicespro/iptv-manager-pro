from contextlib import closing
from fastapi import Depends, HTTPException, Request, Form
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from urllib.parse import urlencode
import html

def controls(pid, rows):
 e=lambda x:html.escape(str(x),quote=True)
 cats=sorted({r['category'] or 'Sans catégorie' for r in rows})
 opts=''.join(f'<option>{e(c)}</option>' for c in cats)
 return f'''<section><h2>Explorer la playlist</h2><label>Recherche<input id="browse-q" placeholder="Nom de chaîne" oninput="filterChannels()"></label><label>Catégorie<select id="browse-cat" onchange="filterChannels()"><option value="">Toutes</option>{opts}</select></label><p id="browse-count"></p><button type="button" onclick="location.href='/browse/export/{pid}?'+new URLSearchParams({{q:document.getElementById('browse-q').value,category:document.getElementById('browse-cat').value}})">Exporter la sélection M3U</button></section><script>function filterChannels(){{let q=document.getElementById('browse-q').value.toLowerCase(),c=document.getElementById('browse-cat').value,n=0;document.querySelectorAll('#channel-table tr[data-channel]').forEach(r=>{{let show=r.dataset.channel.toLowerCase().includes(q)&&(!c||r.dataset.category===c);r.hidden=!show;if(show)n++}});document.getElementById('browse-count').textContent=n+' chaîne(s) affichée(s)'}}document.addEventListener('DOMContentLoaded',filterChannels)</script>'''

def setup(ns):
 app,db,admin,page,esc,attr=[ns[k] for k in ('app','db','admin','page','esc','attr')]
 def members(pid):
  with closing(db()) as c:
   p=ns['list_row'](c,pid)
   rr=c.execute('SELECT channels.* FROM channels JOIN members ON channels.id=members.cid WHERE members.pid=? ORDER BY members.position,channels.id',(pid,)).fetchall()
   return dict(p),[dict(r) for r in rr]
 @app.get('/browse/export/{pid}')
 def export(pid:int,q:str='',category:str='',a=Depends(admin)):
  p,rr=members(pid); lines=['#EXTM3U']
  for r in rr:
   if q.lower() not in r['name'].lower() or (category and category!=(r['category'] or 'Sans catégorie')): continue
   lines.extend([f'#EXTINF:-1 tvg-id="{attr(r["tvg"])}" tvg-logo="{attr(r["logo"])}" group-title="{attr(r["category"])}",{attr(r["name"])}',f'{ns["BASE"]}/l/{p["secret"]}/play/{r["id"]}'])
  return PlainTextResponse('\n'.join(lines)+'\n',media_type='application/x-mpegURL',headers={'Content-Disposition':'attachment; filename="selection.m3u"','Cache-Control':'no-store'})
 @app.get('/browse/preview/{pid}/{cid}',response_class=HTMLResponse)
 def preview(pid:int,cid:int,a=Depends(admin)):
  p,rr=members(pid); r=next((r for r in rr if r['id']==cid),None)
  if not r: raise HTTPException(404)
  u=f'/l/{p["secret"]}/play/{cid}'
  return page(f'<h1>{esc(r["name"])}</h1><a href="/lists/{pid}">Retour à la playlist</a><p>Lecture selon les formats pris en charge par le navigateur.</p><video controls preload="none" style="width:100%;background:black" src="{esc(u)}"></video><p><a href="{esc(u)}">Ouvrir le flux dans un lecteur externe</a></p>')
