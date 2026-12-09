import os
import json
import re
import subprocess
import time
from datetime import datetime
from urllib.parse import urlparse
from prepare import CFG, ROOT, OUT, TZ, S, catalog, load, save, now, panel, key, unsafe_item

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
    current=datetime.now(TZ)
    start=datetime.fromisoformat(CFG['starts_at']) if CFG.get('starts_at') else None
    if start and current<start:print('Activación aún no iniciada');return
    st=load();items=list(st['items'].values());today=current.date().isoformat()
    if any(x['status']=='publishing' for x in items):raise RuntimeError('Hay una emisión pendiente de conciliación; no se publicará otra.')
    attempts=[x for x in items if x.get('attempted_at','').startswith(today) and x.get('slot') in (0,1,2)]
    if len(attempts)>=CFG['daily_limit']:print('Límite diario alcanzado');return
    slot=int(os.environ.get('SLOT','0'))
    if slot not in (0,1,2):raise RuntimeError('Turno inválido')
    if start and current.date()==start.date() and slot!=2:print('Primer día: solo turno nocturno');return
    remaining=min(CFG['batch_size']-sum(x.get('slot')==slot for x in attempts),CFG['daily_limit']-len(attempts))
    if remaining<=0:print('Turno completo');return
    live,errors=catalog()
    live_ids={x['id'] for x in live}
    cat=CFG['rotation'][datetime.now(TZ).weekday()][slot]
    sent=0
    for n in range(remaining):
        history={key(x) for x in items if x['status']=='published'}
        candidates=[x for x in items if x['status']=='pending' and not unsafe_item(x) and x['id'] in live_ids and key(x) not in history and (CFG['approved_all'] or x['id'] in CFG['approved_ids'])]
        if not candidates:print('No hay más placas aprobadas y disponibles');break
        published=sorted([x for x in items if x['status']=='published'],key=lambda x:x.get('published_at',''),reverse=True)
        recent={x.get('genre') for x in published[:3]}
        candidates.sort(key=lambda x:(x['category']!=cat,x.get('genre') in recent,x.get('prepared_at',''),x['id']))
        if sent:time.sleep(20)
        publish_one(st,candidates[0],slot)
        sent+=1
    print(f'Turno {slot}: {sent} publicaciones confirmadas.')



def publish_one(st,item,slot):
    if unsafe_item(item):raise RuntimeError('Texto editorial inválido: se requiere regenerar la placa')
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
    identity=graph('GET',ig,fields='id,username')
    if str(identity.get('username','')).lower()!='cinemate.ig' or str(identity.get('id'))!=ig:
        raise RuntimeError('El token no corresponde a @cinemate.ig')
    item['caption']='¿Ya la viste? Contanos qué te pareció. Y, si todavía no la viste, ¿cuándo la pensás ver?'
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

LAUNCH_IDS = [
    'peliculas-9f0bd657ea4661da34ae', # Casablanca
    'peliculas-1f98d4804921604db448', # A la hora señalada
    'series-0fc163e70e5fa522a13a', # Gasoleros
    'peliculas-93b097271ee0e127f82a', # El bueno, el feo y el malo
    'tv-fdf52f42f342129298f8', # Luzu TV
    'peliculas-a16ea6590672b40ec8bc', # La dama de Shanghái
    'documentales-669159706dde1861b28d', # Tierra del Fuego
    'infantil-8102809fa3bc047f54a6', # Zamba
    'peliculas-fbabd540f3e2ba39061f', # Río Bravo
    'musica-b42a1fc5cbcb657d25d9', # Indio Solari
]

def launch():
    if os.environ.get('LAUNCH_CONFIRM')!='PUBLICAR':
        raise RuntimeError('Confirmación de lanzamiento requerida')
    st=load()
    if any(x['status']=='publishing' for x in st['items'].values()):
        raise RuntimeError('Hay una publicación sin conciliar')
    manifest=json.loads((ROOT/'launch'/'2026-12-09.json').read_text())
    batch_ids=manifest.get('ids',LAUNCH_IDS)
    if (manifest.get('requested') is not True or manifest.get('account')!='cinemate.ig' or manifest.get('mode')!='one-time' or manifest.get('count')!=len(batch_ids) or len(set(batch_ids))!=len(batch_ids) or not 1<=len(batch_ids)<=20):
        raise RuntimeError('Manifiesto de publicación inválido')
    if any(i not in st['items'] for i in batch_ids):
        raise RuntimeError('Faltan placas del lanzamiento')
    live,errors=catalog()
    live_ids={x['id'] for x in live}
    items=[st['items'][i] for i in batch_ids]
    history={key(x) for x in st['items'].values() if x['status']=='published'}
    todo=[x for x in items if x['status']=='pending' and not unsafe_item(x) and key(x) not in history]
    if any(x['id'] not in live_ids for x in todo):
        raise RuntimeError('Algún contenido del lanzamiento ya no está en el catálogo')
    # Verify all public images before attempting the first upload.
    base=os.environ['PUBLIC_BASE_URL'].rstrip('/')
    for x in todo:
        r=S.get(base+'/placas/'+x['id']+'.jpg',timeout=30)
        if not r.ok or 'image/jpeg' not in r.headers.get('Content-Type','') or r.content!=(OUT/'placas'/(x['id']+'.jpg')).read_bytes():
            raise RuntimeError('Placa pública inaccesible o distinta: '+x['title'])
    for n,x in enumerate(todo):
        if key(x) in history:continue
        publish_one(st,x,'launch')
        history.add(key(x))
        if n<len(todo)-1:time.sleep(20)
    print('Lanzamiento: %s de %s publicaciones confirmadas.' % (sum(x['status']=='published' for x in items),len(items)))

if __name__=='__main__':
    if os.environ.get('LAUNCH_CONFIRM'):launch()
    else:run()

