"""One-time, explicitly requested repost. Never deletes media or modifies normal publishing state."""
import os
import json
import sys
import time
from pathlib import Path
from prepare import ROOT, OUT, SITE, S, load, plate, fetch_image, cast_names, unsafe_item, now
from publish import graph, git

MANIFEST=ROOT/'republish'/'2026-12-09.json'
JOURNAL=ROOT/'republish'/'progress-2026-12-09.json'
CAPTION='¿Ya la viste? Contanos qué te pareció. Y, si todavía no la viste, ¿cuándo la pensás ver?'

def targets():
    manifest=json.loads(MANIFEST.read_text())
    ids=manifest['ids']
    if manifest.get('account')!='cinemate.ig' or manifest.get('requested') is not True or len(ids)!=30 or len(set(ids))!=30:
        raise RuntimeError('Manifiesto de republicación inválido')
    st=load()
    items=[st['items'][i] for i in ids]
    if any(x['status']!='published' or not str(x.get('media_id','')).isdigit() for x in items):
        raise RuntimeError('Solo se permiten publicaciones originales verificadas')
    return items

def prepare_images():
    items=targets()
    logo=None
    for item in items:
        source=OUT/'placas'/(item['id']+'.jpg')
        if not source.is_file():raise RuntimeError('Falta placa original: '+item['title'])
        if not unsafe_item(item):continue
        if logo is None:logo=fetch_image(SITE+'/mate-transparent-hd.webp')
        repaired={**item,'cast':cast_names(item.get('cast')),'director':cast_names(item.get('director')),'caption':CAPTION}
        if unsafe_item(repaired):raise RuntimeError('No se pudo limpiar: '+item['title'])
        # Preserve the original file and its historical publication metadata.
        original=source.read_bytes()
        dest=OUT/'republicaciones'/source.name
        dest.parent.mkdir(exist_ok=True)
        try:
            plate(repaired,logo)
            dest.write_bytes(source.read_bytes())
        finally:
            source.write_bytes(original)
    print('Placas verificadas y preparadas:',len(items))

def checkpoint(journal,message):
    JOURNAL.write_text(json.dumps(journal,ensure_ascii=False,indent=2)+'\n')
    git('add',str(JOURNAL.relative_to(ROOT)))
    git('commit','-m',message)
    git('push','origin','HEAD:main')

def publish():
    items=targets()
    ig=os.environ['IG_USER_ID']
    ident=graph('GET',ig,fields='id,username')
    if str(ident.get('id'))!=ig or ident.get('username','').lower()!='cinemate.ig':
        raise RuntimeError('Cuenta incorrecta')
    originals=set()
    params={'fields':'id,media_type','limit':100}
    while True:
        page=graph('GET',ig+'/media',**params)
        originals.update(str(x['id']) for x in page.get('data',[]) if x.get('media_type')=='IMAGE')
        if not page.get('paging',{}).get('next'):break
        after=page.get('paging',{}).get('cursors',{}).get('after')
        if not after or after==params.get('after'):raise RuntimeError('Inventario incompleto')
        params['after']=after
    if any(str(x['media_id']) not in originals for x in items):
        raise RuntimeError('No se confirmaron todas las publicaciones originales')
    journal=json.loads(JOURNAL.read_text()) if JOURNAL.exists() else {}
    if any(x['status']=='attempting' for x in journal.values()):
        raise RuntimeError('Existe una emisión ambigua; no se reintenta automáticamente')
    base=os.environ['PUBLIC_BASE_URL'].rstrip('/')
    urls={}
    for item in items:
        if journal.get(item['id'],{}).get('status')=='published':continue
        rel=('republicaciones/' if unsafe_item(item) else 'placas/')+item['id']+'.jpg'
        expected=(OUT/rel).read_bytes()
        url=base+'/'+rel
        for attempt in range(12):
            r=S.get(url,timeout=30)
            if r.ok and 'image/jpeg' in r.headers.get('Content-Type','') and r.content==expected:break
            time.sleep(5)
        else:raise RuntimeError('La placa pública no coincide: '+item['title'])
        urls[item['id']]=url
    for item in items:
        ident=item['id']
        if ident not in urls:continue
        entry={'status':'attempting','original_media_id':item['media_id'],'started_at':now()}
        journal[ident]=entry
        checkpoint(journal,'Register authorized CineMATE repost attempt')
        container=graph('POST',ig+'/media',image_url=urls[ident],caption=CAPTION)['id']
        entry['container_id']=container
        checkpoint(journal,'Record repost media container')
        for _ in range(12):
            status=graph('GET',container,fields='status_code').get('status_code')
            if status=='FINISHED':break
            if status in ('ERROR','EXPIRED','PUBLISHED'):raise RuntimeError('Contenedor: '+status)
            time.sleep(5)
        else:raise RuntimeError('Contenedor sin confirmar')
        result=graph('POST',ig+'/media_publish',creation_id=container)
        entry.update(status='published',media_id=result['id'],published_at=now())
        checkpoint(journal,'Confirm CineMATE repost')
        print('Republicada:',item['title'],flush=True)
        time.sleep(20)
    print('Republicadas confirmadas:',sum(x['status']=='published' for x in journal.values()),'de',len(items))

if __name__=='__main__':
    if sys.argv[1]=='prepare':prepare_images()
    elif sys.argv[1]=='publish':publish()
    else:raise RuntimeError('Modo inválido')
