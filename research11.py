"""Research Studio core. No Streamlit dependencies or network access until explicitly requested."""
import csv, hashlib, html, io, json, re, datetime, importlib.metadata, zipfile
from collections import Counter
import pandas as pd
LABELS=['Positif','Negatif','Netral']
HUMAN=LABELS+['Campuran','Tidak dapat ditentukan']
NEG={'tidak','bukan','belum','jangan','kurang','tak','ga','gak','nggak','enggak','ngga','tanpa'}
BOUND={'tapi','tetapi','namun','sedangkan','walaupun'}
URL='https://www.googleapis.com/youtube/v3/'
INSET='https://raw.githubusercontent.com/fajri91/InSet/master/'
MODEL='w11wo/indonesian-roberta-base-sentiment-classifier'
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def digest(x): return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def defaults():
    return dict(protocol={},candidates=[],screening={},raw=[],runs=[],samples=[],annotations={},context={},logs=[],checkpoint={},lexicon={})
def decode(value):
    if not isinstance(value,dict): raise ValueError('Research Studio payload tidak valid')
    out=defaults()
    for k,v in out.items():
        if k in value:
            if not isinstance(value[k],type(v)): raise ValueError('Format Research Studio tidak valid: '+k)
            out[k]=value[k]
    return out
def request_json(endpoint,key,params,get=None):
    if get is None:
        import requests
        get=requests.get
    try:
        r=get(URL+endpoint,params={**params,'key':key},timeout=30)
        if not r.ok: raise ValueError('YouTube HTTP '+str(r.status_code))
        return r.json()
    except Exception as e:
        raise ValueError('Permintaan YouTube gagal: '+type(e).__name__+ (': '+str(e) if isinstance(e,ValueError) and str(e).startswith('YouTube HTTP') else '')) from None
def search(key,keyword,limit=20,get=None):
    if not keyword.strip() or not 1<=limit<=200: raise ValueError('Isi keyword dan batas 1–200')
    rows={}; token=None
    while len(rows)<limit:
        obj=request_json('search',key,dict(part='snippet',type='video',q=keyword,order='relevance',maxResults=min(50,limit-len(rows)),**({'pageToken':token} if token else {})),get)
        for item in obj.get('items',[]):
            s=item['snippet']; vid=item['id']['videoId']; rows[vid]=dict(video_id=vid,title=html.unescape(s['title']),channel_title=s['channelTitle'],published_at=s['publishedAt'])
        nxt=obj.get('nextPageToken')
        if not nxt or nxt==token: break
        token=nxt
    ids=list(rows)
    for i in range(0,len(ids),50):
        obj=request_json('videos',key,dict(part='statistics',id=','.join(ids[i:i+50])),get)
        for x in obj.get('items',[]):
            for field,api in [('view_count','viewCount'),('like_count','likeCount'),('comment_count','commentCount')]:
                n=x.get('statistics',{}).get(api); rows[x['id']][field]=int(n) if n is not None else None
    return list(rows.values())
def source_id(vid,cid): return hashlib.sha256(('YouTube|'+vid+'|'+cid).encode()).hexdigest()
def collect_video(key,vid,limit,reply_limit,redact,checkpoint=None,get=None):
    """Per invocation bounded pages, resumable checkpoint. Replies use comments.list, not embedded replies."""
    cp=dict(checkpoint or {}); rows=[]; stamp=now()
    token=cp.get('token'); pending=list(cp.get('pending',[])); tops=cp.get('tops',0); replies=cp.get('replies',0); done=cp.get('done',False)
    def row(x,parent=None):
        s=x['snippet']; ident=source_id(vid,x['id'])
        return dict(ID_Sumber=ident,Video_ID=vid,Parent_ID=source_id(vid,parent) if parent else '',Thread_ID=source_id(vid,parent) if parent else ident,Comment_Type='reply' if parent else 'top',Komentar=redact(s.get('textOriginal',s.get('textDisplay',''))),Likes=s.get('likeCount'),Waktu_komentar=s.get('publishedAt',''),Waktu_koleksi_UTC=stamp,Metode_koleksi='YouTube API / thread / time',Sumber='YouTube')
    status='complete'
    try:
        while not done and tops<limit:
            obj=request_json('commentThreads',key,dict(part='snippet',videoId=vid,maxResults=min(100,limit-tops),order='time',textFormat='plainText',**({'pageToken':token} if token else {})),get)
            for x in obj.get('items',[]):
                s=x['snippet']; top=s['topLevelComment']; rows.append(row(top)); tops+=1
                if s.get('totalReplyCount',0)>0: pending.append({'id':top['id'],'token':None})
            nxt=obj.get('nextPageToken'); done=not nxt or nxt==token or tops>=limit; token=nxt
        while pending and replies<reply_limit:
            p=pending[0]; obj=request_json('comments',key,dict(part='snippet',parentId=p['id'],maxResults=min(100,reply_limit-replies),textFormat='plainText',**({'pageToken':p['token']} if p['token'] else {})),get)
            for x in obj.get('items',[]): rows.append(row(x,p['id'])); replies+=1
            nxt=obj.get('nextPageToken')
            if not nxt or nxt==p['token']: pending.pop(0)
            else: p['token']=nxt
        if pending: status='reply_cap'
    except ValueError as e: status=str(e)
    return rows,dict(token=token,pending=pending,tops=tops,replies=replies,done=done),status
def preprocess(text,stop=False,stem=False,slang=None):
    text=html.unescape(str(text)); minimal=re.sub(r'https?://\S+|www\.\S+',' ',text)
    minimal=re.sub(r'(?<!\w)@[\w.]+',' ',minimal).strip()
    try:
        import emoji
        emoji_count=emoji.emoji_count(minimal); clean=emoji.replace_emoji(minimal,replace=' ')
    except ImportError:
        emoji_count=None; clean=minimal
    clean=' '.join(re.findall(r'[^\W\d_]+',clean.lower()))
    slang=slang or {}; tokens=[w if w in NEG else slang.get(w,w) for w in clean.split()]
    tokens=' '.join(tokens).split()
    if stop:
        from Sastrawi.StopWordRemover.StopWordRemoverFactory import StopWordRemoverFactory
        sw=set(StopWordRemoverFactory().get_stop_words())-NEG-BOUND
        tokens=[w for w in tokens if w not in sw]
    if stem:
        from Sastrawi.Stemmer.StemmerFactory import StemmerFactory
        from functools import lru_cache
        global _stem
        if '_stem' not in globals(): _stem=lru_cache(maxsize=20000)(StemmerFactory().create_stemmer().stem)
        tokens=[w if w in NEG|BOUND else _stem(w) for w in tokens]
    return dict(raw_text=text,clean_text=clean,processed_text=' '.join(tokens),transformer_text=minimal,emoji_count=emoji_count)
def parse_inset(pos,neg,choices=None):
    choices=choices or {}; entries={}
    for name,blob in [('positive',pos),('negative',neg)]:
        for row in csv.DictReader(io.StringIO(blob.decode('utf-8-sig')),delimiter='\t',quoting=csv.QUOTE_NONE):
            word=' '.join(row['word'].lower().split()); weight=int(row['weight'])
            if not word or not (1<=weight<=5 if name=='positive' else -5<=weight<=-1): raise ValueError('Bobot/entri InSet tidak valid')
            entries.setdefault(word,[]).append((name,weight))
    lex={}; conflicts={}
    for w,vs in entries.items():
        weights={v for _,v in vs}
        if len(weights)==1: lex[w]=next(iter(weights))
        else:
            conflicts[w]=vs; selected={v for src,v in vs if src==choices.get(w)}
            if len(selected)==1: lex[w]=next(iter(selected))
    return lex,conflicts
def load_inset(choices=None,fetch=None):
    if fetch is None:
        import requests
        def fetch(url):
            r=requests.get(url,timeout=30); r.raise_for_status(); return r.content
    pos=fetch(INSET+'positive.tsv'); neg=fetch(INSET+'negative.tsv')
    lex,conflicts=parse_inset(pos,neg,choices)
    return dict(weights=lex,conflicts=conflicts,choices=choices or {},source=INSET,sha256=[hashlib.sha256(x).hexdigest() for x in (pos,neg)],retrieved=now())
def scorer(lex,window=3):
    usable={k:v for k,v in lex.items() if not set(k.split())&(NEG|BOUND)}
    maxlen=max(map(lambda x:len(x.split()),usable),default=1)
    def score(text):
        words=text.split(); i=0; scope=0; total=0; matches=[]; matched=0
        while i<len(words):
            w=words[i]
            if w in NEG: scope=window; i+=1; continue
            if w in BOUND: scope=0; i+=1; continue
            for n in range(min(maxlen,len(words)-i),0,-1):
                phrase=' '.join(words[i:i+n])
                if phrase in usable:
                    weight=usable[phrase]*(-1 if scope else 1); total+=weight; matched+=n; matches.append([phrase,weight]); i+=n; scope=0; break
            else: i+=1; scope=max(0,scope-1)
        return dict(inset_score=total,inset_label='Positif' if total>0 else 'Negatif' if total<0 else 'Netral',matched_tokens=matched,token_count=len(words),no_lexicon_match=not matched,matches=matches)
    return score
def hybrid(row,threshold=.8):
    a=row.get('inset_label'); b=row.get('transformer_label'); confidence=row.get('transformer_score',0)
    if row.get('no_lexicon_match') and b in LABELS and confidence>=threshold: return b
    if a==b and a in LABELS and not row.get('no_lexicon_match'): return a
    return 'Perlu review'
def transformer(texts,model=MODEL,revision=None,device=-1):
    from transformers import pipeline
    p=pipeline('sentiment-analysis',model=model,revision=revision,device=device)
    out=[]
    for i in range(0,len(texts),16):
        batch=texts[i:i+16]
        try: preds=p(batch,batch_size=4,truncation=True,max_length=512)
        except RuntimeError: preds=p(batch,batch_size=1,truncation=True,max_length=512)
        if len(preds)!=len(batch): raise RuntimeError('Jumlah hasil tidak cocok')
        for text,x in zip(batch,preds):
            label={'positive':'Positif','negative':'Negatif','neutral':'Netral'}.get(x['label'].lower(),'Tidak dapat ditentukan')
            out.append(dict(transformer_label=label,transformer_score=float(x['score']),truncated=len(p.tokenizer.encode(text,add_special_tokens=True,truncation=False))>512))
    return out, getattr(p.model.config,'_commit_hash',None) or revision
def run_analysis(rows,config,lexicon=None,predict=None):
    out=[]; mode=config['mode']; model_revision=None
    for r in rows:
        p=preprocess(r['Komentar'],config.get('stop'),config.get('stem'),config.get('slang'))
        out.append(dict(ID=r['ID'],**p))
    if mode in ('InSet','Comparative','Hybrid'):
        if not lexicon or not lexicon.get('weights'): raise ValueError('Muat InSet asli terlebih dahulu')
        score=scorer(lexicon['weights'],config.get('window',3))
        for r in out: r.update(score(r['processed_text']))
    if mode in ('Transformer','Comparative','Hybrid'):
        pred,model_revision=(predict or transformer)([r['transformer_text'] for r in out],revision=config.get('revision'))
        if len(pred)!=len(out): raise ValueError('Jumlah prediksi tidak cocok')
        for r,x in zip(out,pred): r.update(x)
    if mode in ('Comparative','Hybrid'):
        for r in out:
            r['agreement']=r['inset_label']==r['transformer_label'] and not r['no_lexicon_match']
            r['hybrid_label']=hybrid(r,config.get('threshold',.8))
    return dict(id=digest([rows,config,now()])[:20],at=now(),dataset_hash=digest(rows),config=config,model_revision=model_revision,lexicon_hash=lexicon.get('sha256') if lexicon else None,lexicon_snapshot=lexicon if mode in ('InSet','Comparative','Hybrid') else {},results=out)
def sample(rows,n,seed,stratified=False,field='inset_label'):
    d=pd.DataFrame(rows)
    if d.empty or n<1: raise ValueError('Data/sampel kosong')
    if not stratified: return d.sample(min(n,len(d)),random_state=seed).ID.tolist()
    if field not in d: raise ValueError('Strata tidak tersedia')
    # round-robin equal allocation; not population representative without weights
    groups=[g.sample(frac=1,random_state=seed).ID.tolist() for _,g in d.groupby(field)]
    result=[]
    while groups and len(result)<n:
        for g in groups:
            if g and len(result)<n: result.append(g.pop())
        groups=[g for g in groups if g]
    return result
def evaluation(rows,annotations,field):
    from sklearn.metrics import classification_report,confusion_matrix,accuracy_score
    eligible=[r for r in rows if annotations.get(r['ID'],{}).get('label') in LABELS]
    valid=[r for r in eligible if r.get(field) in LABELS]
    errors=[dict(ID=r['ID'],raw_text=r['raw_text'],prediction=r[field],human_label=annotations[r['ID']]['label']) for r in valid if r[field]!=annotations[r['ID']]['label']]
    if not valid: return dict(n=0,eligible=len(eligible),errors=[])
    y=[annotations[r['ID']]['label'] for r in valid]; p=[r[field] for r in valid]
    return dict(n=len(valid),eligible=len(eligible),accuracy=accuracy_score(y,p),report=classification_report(y,p,labels=LABELS,output_dict=True,zero_division=0),matrix=confusion_matrix(y,p,labels=LABELS).tolist(),errors=errors)
def manifest(run,protocol):
    packages={}
    for p in ['pandas','scikit-learn','Sastrawi','emoji','transformers','torch']:
        try: packages[p]=importlib.metadata.version(p)
        except importlib.metadata.PackageNotFoundError: packages[p]=None
    return dict(version='11.0',run={k:v for k,v in run.items() if k not in ('results','lexicon_snapshot')},protocol=run.get('protocol',protocol),packages=run.get('packages',packages))
def notebook(run,lex):
    # Export exact scoring implementation and selected weights; no comment text in notebook.
    import inspect
    source='import re\nNEG='+repr(NEG)+'\nBOUND='+repr(BOUND)+'\n'+inspect.getsource(scorer)
    setup='import pandas as pd\nfrom google.colab import files\nfiles.upload()\nimport json\nwith open("analysis_results.json",encoding="utf-8") as f: df=pd.DataFrame(json.load(f))'
    code=source+'\nlex='+repr(lex.get('weights',{}))+'\nscore=scorer(lex,'+str(run['config'].get('window',3))+')\nif lex:\n    display(pd.DataFrame([score(t) for t in df.processed_text]))'
    return json.dumps(dict(nbformat=4,nbformat_minor=5,metadata={'kernelspec':{'name':'python3','display_name':'Python 3','language':'python'}},cells=[dict(cell_type='markdown',id='intro',metadata={},source=['# NetnoSense 11.0 reproducibility\nUpload analysis_results.json. Rechecks InSet scoring on exported processed text; Transformer inference is not reproduced here.']),*[dict(cell_type='code',id=str(i),metadata={},source=s.splitlines(keepends=True),execution_count=None,outputs=[]) for i,s in enumerate([setup,code])]]),ensure_ascii=False).encode()

def unscored_legacy(rows,existing_ids,project,case_fn):
    """Add exclusively new rows for blind human coding; never manufacture predictions."""
    out=[]
    for raw in rows:
        ident=raw['ID_Sumber']
        if ident in existing_ids or not str(raw['Komentar']).strip(): continue
        existing_ids.add(ident)
        row=dict(raw,ID=ident,Proyek=project,Kasus=case_fn(raw.get('Video_ID','')),Sumber=raw.get('Sumber','Lainnya'),Normalisasi=preprocess(raw['Komentar'])['clean_text'])
        row.update(Sentimen_AI='Tidak dapat ditentukan',Sentimen_Konteks_Saran='Tidak dapat ditentukan',Skor_Model=None,Model='Tidak dijalankan',Relevansi='Belum diperiksa',Relevansi_Saran='Belum diperiksa',Kode_Saran='Belum teridentifikasi',Emosi_Saran='Belum teridentifikasi',Aspek_Saran='Belum teridentifikasi')
        for col in ['Coder_1','Coder_2','Sentimen_Restoran','Sentimen_Kreator','Sentimen_Konten','Sentimen_Komunitas']: row[col]='Belum divalidasi'
        for col in ['Kode_Peneliti','Kategori_Peneliti','Tema_Peneliti','Catatan']: row[col]=''
        out.append(row)
    return out
