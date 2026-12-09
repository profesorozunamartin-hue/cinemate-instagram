import hashlib
import html
import io
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urljoin, urlparse
from datetime import datetime
from zoneinfo import ZoneInfo
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'public'
STATE=ROOT/'state.json'
CFG=json.loads((ROOT/'config.json').read_text())
SITE=CFG['site'].rstrip('/')
TZ=ZoneInfo('America/Argentina/Cordoba')
CATS={'peliculas':'Películas','series':'Series','tv':'TV en vivo','documentales':'Documentales','infantil':'Infantil','musica':'Música'}
S=requests.Session()
S.headers['User-Agent']='CineMATE Instagram editorial preview/1.0'
Image.MAX_IMAGE_PIXELS=24000000

def now(): return datetime.now(TZ).isoformat()
def load(): return json.loads(STATE.read_text()) if STATE.exists() else {'items':{},'errors':[]}
def save(st):
    STATE.write_text(json.dumps(st,ensure_ascii=False,indent=2)+'\n')
def get(path):
    r=S.get(urljoin(SITE+'/',path),timeout=35);r.raise_for_status();return r
def norm(s):
    return re.sub(r'[^a-z0-9]+',' ',unicodedata.normalize('NFKD',str(s or '')).encode('ascii','ignore').decode().lower()).strip()
def val(x): return ', '.join(map(str,x)) if isinstance(x,list) else str(x or '')
def cast_names(value):
    # Accept actor objects, names, or legacy Python/JSON representations.
    import ast
    if isinstance(value,str):
        value=value.strip()
        if value.startswith(('{','[')):
            try:
                value=ast.literal_eval(value)
            except (ValueError,SyntaxError):
                try: value=json.loads(value)
                except (ValueError,TypeError): return ''
    if isinstance(value,dict): value=[value]
    if isinstance(value,(list,tuple)):
        names=[]
        for actor in value:
            name=actor.get('name','') if isinstance(actor,dict) else actor
            if isinstance(name,str):
                name=name.strip()
                if name and not unsafe_cast(name) and name not in names: names.append(name)
        return ', '.join(names[:5])
    if isinstance(value,str) and not unsafe_cast(value):
        return ', '.join(part.strip() for part in value.split(',')[:5] if part.strip())
    return ''
def unsafe_cast(value):
    return bool(re.search(r'[{}\[\]]|https?://|["\x27](?:id|name|photo)["\x27]\s*:',str(value or ''),re.I))
def unsafe_item(item):
    return unsafe_cast(item.get('cast')) or unsafe_cast(item.get('director')) or bool(re.search(r'["\x27](?:id|name|photo)["\x27]\s*:|image\.tmdb\.org',item.get('caption',''),re.I))
def key(item): return norm(item['title'])+'|'+val(item['year'])
def image_url(s):
    s=val(s).strip()
    if re.fullmatch(r'[\w-]{11}',s): return 'https://i.ytimg.com/vi/'+s+'/hqdefault.jpg'
    u=urljoin(SITE+'/',s)
    return u if s and urlparse(u).scheme=='https' else ''
def convert(x,cat):
    title=val(x.get('title') or x.get('name')).strip()
    raw=val(x.get('id') or x.get('slug') or title)
    image=image_url(x.get('poster') or x.get('logo') or x.get('image') or x.get('backdrop'))
    if not title or not image or not raw or x.get('published') is False: return None
    if cat=='peliculas' and (x.get('channel') or not x.get('url')): return None
    if cat=='infantil' and x.get('reference'): return None
    return {'id':cat+'-'+hashlib.sha256(raw.encode()).hexdigest()[:20],'source_id':raw,'category':cat,'title':title,'year':val(x.get('year')),'director':cast_names(x.get('director')),'cast':cast_names(x.get('castNames') or x.get('cast')),'genre':val(x.get('genre') or x.get('category')),'publisher':val(x.get('publisher') or x.get('country')),'image':image}

def catalog():
    rows=[];errors=[]
    sources=[('/api/catalog','movies','peliculas'),('/series-data.json','series','series'),('/collections-data.json','items',None)]
    for path,field,cat in sources:
        try:
            for x in get(path).json()[field]:
                kind=cat or x.get('section')
                if kind not in CATS: continue
                if not cat and not (x.get('playlist') or x.get('video') or x.get('episodes')):continue
                if cat=='series' and not (x.get('playlist') or x.get('episodes')):continue
                item=convert(x,kind)
                if item: rows.append(item)
        except Exception as e: errors.append(path+': '+type(e).__name__)
    try:
        match=re.search(r'<script\s+id="tvCatalog"\s+type="application/json">([\s\S]*?)</script>',get('/tv.html').text)
        for x in json.loads(match.group(1)):
            item=convert(x,'tv')
            if item: rows.append(item)
    except Exception as e: errors.append('TV: '+type(e).__name__)
    if not rows: raise RuntimeError('No se pudo consultar el catálogo')
    unique={}
    for x in rows:
        unique.setdefault(x['id'],x)
    return list(unique.values()),errors

def fetch_image(url):
    with S.get(url,timeout=(8,20),stream=True) as r:
        r.raise_for_status()
        if not r.headers.get('Content-Type','').lower().startswith('image/'): raise ValueError('Not an image')
        chunks=[];size=0
        for chunk in r.iter_content(65536):
            size+=len(chunk)
            if size>12000000:raise ValueError('Image too large')
            chunks.append(chunk)
    im=Image.open(io.BytesIO(b''.join(chunks)));im.load()
    if min(im.size)<70:raise ValueError('Image too small')
    return im.convert('RGBA')

def font(size,serif=False,bold=False):
    name=('DejaVuSerif' if serif else 'DejaVuSans')+('-Bold' if bold else '')+'.ttf'
    return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/'+name,size)
def wrap(draw,txt,f,width,max_lines):
    lines=[];line=''
    for w in str(txt).split():
        if draw.textlength(w,font=f)>width:
            # Break exceptionally long tokens rather than drawing beyond frame.
            parts=[];p=''
            for ch in w:
                if p and draw.textlength(p+ch,font=f)>width:parts.append(p);p=''
                p+=ch
            if p:parts.append(p)
        else:parts=[w]
        for part in parts:
            new=(line+' '+part).strip()
            if line and draw.textlength(new,font=f)>width:lines.append(line);line=part
            else:line=new
    if line:lines.append(line)
    if len(lines)>max_lines:
        lines=lines[:max_lines];last=lines[-1]
        while last and draw.textlength(last+'…',font=f)>width:last=last[:-1]
        lines[-1]=last.rstrip()+'…'
    return lines
def draw_lines(d,txt,x,y,width,size,color,max_lines=3,serif=False,bold=False):
    f=font(size,serif,bold);lines=wrap(d,txt,f,width,max_lines)
    for line in lines:d.text((x,y),line,font=f,fill=color);y+=int(size*1.25)
    return y
def plate(item,logo):
    # Deliberately use the existing artwork, never synthesize a substitute.
    source=fetch_image(item['image'])
    W,H=1080,1350
    bg=Image.new('RGB',(W,H))
    p=bg.load()
    for y in range(H):
        for x in range(W):
            g=max(0,1-(((x-300)/950)**2+((y-730)/850)**2)**.5)
            p[x,y]=(int(4+18*g),int(13+43*g),int(26+56*g))
    d=ImageDraw.Draw(bg);gold='#d5ad68';cream='#f6e8cd'
    d.rectangle((10,10,1069,1339),outline='#977345',width=3)
    d.polygon([(0,215),(1080,179),(1080,193),(0,229)],fill=gold)
    d.polygon([(0,230),(1080,194),(1080,200),(0,236)],fill='#77502d')
    lg=ImageOps.contain(logo,(166,170),Image.Resampling.LANCZOS)
    bg.paste(lg,(92+(166-lg.width)//2,24+(170-lg.height)//2),lg)
    d=ImageDraw.Draw(bg);d.text((278,43),'CineMATE',font=font(104,True,True),fill=cream,stroke_width=1,stroke_fill='#917343')
    d.text((289,158),'TU ENCUENTRO CON EL CINE',font=font(24,False,True),fill=gold)
    # Film strip, gold edges and perforations.
    strip=Image.new('RGBA',(1280,105),(9,18,28,255));sd=ImageDraw.Draw(strip)
    for yy in (3,101):sd.line((0,yy,1280,yy),fill='#a87e4b',width=5)
    for x in range(0,1280,60):
        for yy in (12,77):sd.rounded_rectangle((x+6,yy,x+38,yy+15),radius=3,fill='#bc925a')
        sd.rectangle((x+1,32,x+57,72),outline='#745a3e',width=2)
    strip=strip.rotate(-9,expand=True,resample=Image.Resampling.BICUBIC)
    bg.paste(strip,(-90,1130),strip)
    frame=Image.new('RGBA',(520,765),'#e5ce9f');fd=ImageDraw.Draw(frame);fd.rectangle((5,5,514,759),fill='#071321')
    art=ImageOps.contain(source,(494,739),Image.Resampling.LANCZOS)
    frame.paste(art,((520-art.width)//2,(765-art.height)//2),art)
    frame=frame.rotate(3,expand=True,resample=Image.Resampling.BICUBIC)
    bg.paste(frame,(23,255),frame)
    d=ImageDraw.Draw(bg)
    x=590;y=276;w=440
    title=item['title'];size=66 if len(title)<24 else 51 if len(title)<45 else 42
    y=draw_lines(d,title,x,y,w,size,cream,4,True,True)+12
    y=draw_lines(d,item['year'] or CATS[item['category']].upper(),x,y,w,37,gold,2,False,True)+15
    for label,value in [('Dirección',item['director']),('Reparto',item['cast']),('Género',item['genre']),('Categoría',CATS[item['category']]),('Origen',item['publisher'])]:
        if not value or y>930:continue
        d.line((x,y,x+w,y),fill='#9d7945',width=2);y+=15
        y=draw_lines(d,label,x,y,w,29,gold,1,False,True)+3
        y=draw_lines(d,value,x,y,w,30,cream,min(3,max(1,(1030-y)//38)))+17
    d.rounded_rectangle((390,1152,1040,1288),radius=15,fill='#800d17',outline=gold,width=4)
    d.text((420,1170),'DISPONIBLE EN',font=font(28,False,True),fill=cream)
    d.text((420,1208),'CineMATE',font=font(57,True,True),fill='#ffe2a7')
    d.polygon([(942,1194),(942,1255),(991,1224)],fill='#ffe2a7')
    path=OUT/'placas'/(item['id']+'.jpg');path.parent.mkdir(parents=True,exist_ok=True)
    bg.save(path,'JPEG',quality=90,optimize=True)
    return path

def caption(item):
    first=item['title']+(' ('+item['year']+')' if item['year'] else '')
    parts=[first]
    if item['director']:parts.append('Dirección: '+item['director'])
    if item['cast']:parts.append('Reparto: '+item['cast'])
    parts.append('Podés '+('escucharlo' if item['category']=='musica' else 'verlo')+' en CineMATE.')
    return '\n\n'.join(parts)[:2100]

def prepare(st,initial=False):
    rows,errors=catalog()
    st['errors']=errors;st['last_sync']=now();active={x['id'] for x in rows}
    for i in st['items'].values():i['available']=i['id'] in active
    logo=fetch_image(SITE+'/mate-transparent-hd.webp')
    by_id={x['id']:x for x in rows}
    for item in st['items'].values():
        if item['status']!='pending' or not unsafe_item(item):continue
        fresh=by_id.get(item['id'])
        if not fresh:continue
        repaired={**item,**fresh}
        repaired['caption']=caption(repaired)
        if unsafe_item(repaired):continue
        try:plate(repaired,logo)
        except Exception as e:
            st['errors'].append(item['title']+': reparación '+type(e).__name__);continue
        item.update(repaired)
        save(st)
    existing=set(key(x) for x in st['items'].values())
    for cat,quota in CFG['initial'].items():
        count=sum(x['category']==cat and x['status']=='pending' and x.get('available') for x in st['items'].values())
        candidates=[x for x in rows if x['category']==cat and x['id'] not in st['items'] and key(x) not in existing]
        # Classic films first, varied genres; stable ranking.
        candidates.sort(key=lambda x:(0 if x['year'].isdigit() and int(x['year'])<1970 else 1,hashlib.sha256(x['id'].encode()).hexdigest()))
        for item in candidates:
            if count>=quota:break
            if key(item) in existing:continue
            try:plate(item,logo)
            except Exception as e:
                st['errors'].append(item['title']+': '+type(e).__name__);continue
            item.update(status='pending',available=True,prepared_at=now(),caption=caption(item))
            st['items'][item['id']]=item;existing.add(key(item));count+=1
            save(st)
    save(st)

def panel(st):
    OUT.mkdir(exist_ok=True)
    esc=html.escape
    entries=sorted(st['items'].values(),key=lambda x:(x['status'],x['category'],x['title']))
    cards=[]
    for x in entries:
        status=x['status'];approved=CFG['approved_all'] or x['id'] in CFG['approved_ids']
        cards.append(f'<article><img loading="lazy" src="placas/{esc(x["id"])}.jpg" alt="{esc(x["title"])}"><div><small>{esc(CATS[x["category"]])} · {esc(status)} · {"aprobada" if approved else "por revisar"}</small><h2>{esc(x["title"])}</h2><p>{esc(x["caption"])}</p><small>ID: {esc(x["id"])}</small></div></article>')
    counts={s:sum(x['status']==s for x in entries) for s in ['pending','publishing','published']}
    errs=''.join('<li>'+esc(e)+'</li>' for e in st.get('errors',[])[:50])
    page='<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CineMATE Instagram</title><style>body{background:#101b25;color:#f6eddf;font:18px system-ui;margin:0;padding:24px}main{max-width:1260px;margin:auto}h1{font-size:38px;color:#e5bd77}h2{font-size:20px}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(245px,1fr));gap:20px}article{border:1px solid #53616b;border-radius:12px;overflow:hidden;background:#172632}article img{width:100%;display:block}article div{padding:14px}p{white-space:pre-line}small{color:#c8bda9;overflow-wrap:anywhere}a{color:#e5bd77}</style><main><h1>CineMATE Instagram</h1><p>'+('Publicación habilitada' if CFG['enabled'] else 'Publicación pausada')+' · '+str(counts['pending'])+' pendientes · '+str(counts['published'])+' publicadas · '+str(counts['publishing'])+' en revisión</p><p>Última sincronización: '+esc(st.get('last_sync','Sin ejecutar'))+'</p><p>Panel de consulta. Las aprobaciones se gestionan en config.json.</p><details><summary>Incidencias</summary><ul>'+errs+'</ul></details><section>'+''.join(cards)+'</section></main></html>'
    (OUT/'index.html').write_text(page)
    (OUT/'status.json').write_text(json.dumps({'counts':counts,'enabled':CFG['enabled'],'last_sync':st.get('last_sync')},ensure_ascii=False))

if __name__=='__main__':
    st=load();prepare(st,True);panel(st)
    print('Placas preparadas:',sum(x['status']=='pending' for x in st['items'].values()))
