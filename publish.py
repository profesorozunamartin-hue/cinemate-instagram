import os
import re
import subprocess
import time
from datetime import datetime
from urllib.parse import urlparse
from prepare import CFG, ROOT, OUT, TZ, S, catalog, load, save, now, panel, key

def git(*args):
    subprocess.run(['git',*args],cwd=ROOT,check=True)
def checkpoint(st,message):
    save(st);panel(st)
    git('add','state.json','public')
    if subprocess.run(['git','diff','--cached','--quiet'],cwd=ROOT).returncode:
        git('commit','-m',message);git('push','origin','HEAD:main')
def graph(method,path,**params):
    host=os.environ['IG_GRAPH_HOST']
    version=os.environ['IG_GRAPH_VERSION']
    if host not in ('graph.facebook.com','graph.instagram.com') or not re.fullmatch(r'v\d+\.\d+',version):raise RuntimeError('Configuración de Meta inválida')
    token=os.environ['IG_ACCESS_TOKEN']
    if not token:raise RuntimeError('Falta token de Meta')
    url=f'https://{host}/{version}/{path}'
    r=S.request(method,url,headers={'Authorization':'Bearer '+token},params=params if method=='GET' else None,data=params if method=='POST' else None,timeout=35)
    try:data=r.json()
    except Exception:raise RuntimeError('Meta devolvió una respuesta inválida') from None
    if not r.ok or 'error' in data:
        err=data.get('error',{})
        raise RuntimeError(f'Meta HTTP {r.status_code}; código {err.get("code","?")}; subcódigo {err.get("error_subcode","?")}')
    return data

def run():
    if not CFG['enabled']:print('Publicación pausada');return
    st=load();items=list(st['items'].values());today=datetime.now(TZ).date().isoformat()
    if any(x['status']=='publishing' for x in items):raise RuntimeError('Hay una emisión pendiente de conciliación; no se publicará otra.')
    attempts=[x for x in items if x.get('attempted_at','').startswith(today)]
    if len(attempts)>=CFG['daily_limit']:print('Límite diario alcanzado');return
    slot=int(os.environ.get('SLOT','0'))
    if slot not in (0,1,2):raise RuntimeError('Turno inválido')
    if any(x.get('slot')==slot for x in attempts):print('Turno ya utilizado');return
    live,errors=catalog()
    live_ids={x['id'] for x in live}
    history={key(x) for x in items if x['status']=='published'}
    candidates=[x for x in items if x['status']=='pending' and x['id'] in live_ids and key(x) not in history and (CFG['approved_all'] or x['id'] in CFG['approved_ids'])]
    if not candidates:print('No hay placas aprobadas y disponibles');return
    cat=CFG['rotation'][datetime.now(TZ).weekday()][slot]
    published=sorted([x for x in items if x['status']=='published'],key=lambda x:x.get('published_at',''),reverse=True)
    recent={x.get('genre') for x in published[:3]}
    candidates.sort(key=lambda x:(x['category']!=cat,x.get('genre') in recent,x.get('prepared_at',''),x['id']))
    item=candidates[0]
    base=os.environ['PUBLIC_BASE_URL'].rstrip('/')
    if urlparse(base).scheme!='https' or not urlparse(base).netloc:raise RuntimeError('PUBLIC_BASE_URL debe ser HTTPS')
    image=base+'/placas/'+item['id']+'.jpg'
    expected=(OUT/'placas'/(item['id']+'.jpg')).read_bytes()
    with S.get(image,timeout=30) as r:
        if r.status_code!=200 or 'image/jpeg' not in r.headers.get('Content-Type','') or r.content!=expected:raise RuntimeError('La placa pública todavía no coincide con el archivo local')
    ig=os.environ['IG_USER_ID']
    if not ig.isdigit():raise RuntimeError('IG_USER_ID inválido')
    # Validate configuration before marking the item as an attempted publication.
    if not os.environ.get('IG_ACCESS_TOKEN') or not os.environ.get('IG_GRAPH_VERSION') or not os.environ.get('IG_GRAPH_HOST'):raise RuntimeError('Faltan credenciales o configuración de Meta')
    item.update(status='publishing',attempted_at=now(),slot=slot)
    checkpoint(st,'Register Instagram publication attempt before contacting Meta')
    try:
        result=graph('POST',ig+'/media',image_url=image,caption=item['caption'])
        container=result['id'];item['container_id']=container
        checkpoint(st,'Record Instagram media container')
        for _ in range(12):
            status=graph('GET',container,fields='status_code').get('status_code')
            if status=='FINISHED':break
            if status in ('ERROR','EXPIRED','PUBLISHED'):raise RuntimeError('Estado del contenedor: '+status)
            time.sleep(5)
        else:raise RuntimeError('Contenedor todavía no disponible')
        result=graph('POST',ig+'/media_publish',creation_id=container)
        item.update(status='published',media_id=result['id'],published_at=now())
        checkpoint(st,'Record successful Instagram publication')
        print('Publicada:',item['title'])
    except Exception as e:
        # Do not retry an ambiguous publish. The journal remains persisted.
        print('Revisar la emisión en Meta antes de reintentar:',type(e).__name__)
        raise RuntimeError('Publicación no confirmada; requiere conciliación') from None

if __name__=='__main__':run()
