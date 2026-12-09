"""Owner-only Streamlit pages, using existing project persistence callback."""
import json, io, zipfile
import pandas as pd
import research11 as r

def page(st,menu,save,redact,stable_case):
    q=st.session_state; s=q.studio11
    def commit(action):
        q.studio11=s; save('Research Studio 11',action)
        q.version+=1; st.rerun()
    def csv_download(label,frame,name):
        # spreadsheet formula injection prevention
        frame=frame.copy()
        for c in frame:
            frame[c]=frame[c].map(lambda x: "'"+x if isinstance(x,str) and x.startswith(('=','+','-','@','\t','\r')) else x)
        st.download_button(label,frame.to_csv(index=False).encode('utf-8-sig'),name,mime='text/csv')
    def corpus():
        rows={str(x['ID']):dict(ID=str(x['ID']),Komentar=str(x['Komentar']),Video_ID=str(x.get('Video_ID','')),Parent_ID=str(x.get('Parent_ID','')),Thread_ID=str(x.get('Thread_ID','')),Comment_Type=str(x.get('Comment_Type','unknown'))) for x in q.data.to_dict('records')}
        for x in s['raw']:
            ident=x['ID_Sumber']; rows.setdefault(ident,dict(ID=ident,Komentar=x['Komentar'],Video_ID=x.get('Video_ID',''),Parent_ID=x.get('Parent_ID',''),Thread_ID=x.get('Thread_ID',''),Comment_Type=x.get('Comment_Type','unknown')))
        return list(rows.values())
    if menu=='21':
        st.header('Research setup & screening')
        with st.form('protocol11'):
            p={k:st.text_area(label,s['protocol'].get(k,'')) for k,label in [('topic','Topik'),('question','Research question'),('keywords','Keyword'),('period','Periode'),('criteria','Kriteria inklusi/eksklusi'),('ethics','Etika dan izin'),('design','Desain penelitian & unit analisis')]}
            if st.form_submit_button('Simpan protokol'):
                s['protocol']=p; commit('Protokol')
        key=st.text_input('YouTube API key (tidak disimpan)',type='password')
        keyword=st.text_input('Keyword pencarian',s['protocol'].get('keywords',''))
        limit=st.number_input('Maksimum kandidat',1,200,20)
        if st.button('Cari kandidat',disabled=not(key and keyword)):
            try:
                found=r.search(key,keyword,int(limit)); s['candidates']=list({x['video_id']:x for x in s['candidates']+found}.values()); s['logs'].append(dict(at=r.now(),action='search',keyword=keyword,n=len(s['candidates']))); commit('Pencarian kandidat')
            except ValueError as e: st.error(str(e))
        manual=st.text_input('ID video langsung (11 karakter)')
        if st.button('Tambahkan kandidat manual'):
            import re
            if not re.fullmatch(r'[A-Za-z0-9_-]{11}',manual): st.error('ID tidak valid')
            else:
                if manual not in {x['video_id'] for x in s['candidates']}: s['candidates'].append(dict(video_id=manual,title='Kandidat manual'))
                commit('Kandidat manual')
        if s['candidates']:
            df=pd.DataFrame(s['candidates'])
            df['status']=[s['screening'].get(x,{}).get('status','Pending') for x in df.video_id]
            df['reason']=[s['screening'].get(x,{}).get('reason','') for x in df.video_id]
            with st.form('screen11'):
                ed=st.data_editor(df,disabled=[x for x in df if x not in ('status','reason')],column_config={'status':st.column_config.SelectboxColumn(options=['Pending','Included','Excluded'])},hide_index=True)
                if st.form_submit_button('Simpan screening'):
                    if any(x['status']!='Pending' and not str(x['reason']).strip() for x in ed.to_dict('records')): st.error('Alasan wajib untuk Included/Excluded')
                    else:
                        s['screening'].update({x['video_id']:dict(status=x['status'],reason=x['reason']) for x in ed.to_dict('records')}); commit('Screening manual')
    elif menu=='22':
        st.header('YouTube collection & replies')
        st.warning('Data disamarkan sebelum disimpan, bukan salinan verbatim beridentitas. Batas retensi API lama tetap berlaku. Koleksi bukan sampel acak.')
        ids=[x for x,v in s['screening'].items() if v['status']=='Included']
        selected=st.multiselect('Video disetujui',ids)
        key=st.text_input('YouTube API key',type='password')
        n=st.number_input('Batas komentar utama/video',1,2000,100)
        m=st.number_input('Batas balasan total/video',0,5000,200)
        ok=st.checkbox('Izin pengumpulan dan penyimpanan telah diperiksa')
        if st.button('Koleksi / lanjutkan',disabled=not(selected and key and ok)):
            for vid in selected:
                cp=s['checkpoint'].get(vid,{})
                rows,cp,status=r.collect_video(key,vid,int(n),int(m),redact,cp)
                s['checkpoint'][vid]=cp; known={x['ID_Sumber'] for x in s['raw']}
                for x in rows:
                    if x['ID_Sumber'] not in known: s['raw'].append(x); known.add(x['ID_Sumber'])
                s['logs'].append(dict(at=r.now(),action='collect',video=vid,count=len(rows),status=status,top_limit=int(n),reply_limit=int(m)))
            commit('Koleksi thread')
        f=st.file_uploader('Impor CSV / Excel anonim',type=['csv','xlsx'])
        if f:
            try:
                df=pd.read_csv(f,keep_default_na=False,dtype=str) if f.name.endswith('.csv') else pd.read_excel(f).fillna('')
                col=st.selectbox('Kolom komentar',list(df))
                if st.button('Simpan snapshot impor',disabled=not ok):
                    import hashlib
                    raw=f.getvalue(); prefix=hashlib.sha256(raw).hexdigest()
                    known={x['ID_Sumber'] for x in s['raw']}
                    for i,x in enumerate(df.to_dict('records')):
                        ident=hashlib.sha256((prefix+str(i)).encode()).hexdigest()
                        if ident not in known:
                            s['raw'].append(dict(ID_Sumber=ident,Komentar=redact(x[col]),Video_ID=str(x.get('video_id',x.get('Video_ID',''))),Parent_ID=str(x.get('Parent_ID','')),Thread_ID=str(x.get('Thread_ID','')),Comment_Type=str(x.get('Comment_Type','unknown')),Metode_koleksi=str(x.get('Metode_koleksi','Import')),Waktu_koleksi_UTC=str(x.get('Waktu_koleksi_UTC',''))))
                    s['logs'].append(dict(at=r.now(),action='import',hash=prefix)); commit('Impor anonim')
            except Exception: st.error('File tidak valid')
        st.metric('Komentar snapshot',len(s['raw']))
        if s['raw']:
            df=pd.DataFrame(s['raw']); st.dataframe(df.head(50)); csv_download('Raw anonim CSV',df,'raw_anonymous.csv')
            if st.button('Tambahkan snapshot ke antrean modul 01 (untuk coder/publikasi lama)'):
                data=df.copy()
                data['Kasus']=[stable_case('YouTube',str(x),q.raw_registry) for x in data.Video_ID.fillna('')]
                data['Sumber']=data.get('Sumber',pd.Series('Lainnya',index=data.index)).fillna('Lainnya')
                merged=pd.concat([q.raw,data],ignore_index=True); src_ids=merged.ID_Sumber.fillna('').astype(str); q.raw=merged[~(src_ids.ne('') & src_ids.duplicated())].reset_index(drop=True); q.raw_mode='YouTube API'; commit('Antrean modul legacy')
            if st.button('Tambahkan komentar baru untuk coding manusia TANPA Transformer'):
                new=r.unscored_legacy(s['raw'],set(q.data.get('ID',[])),q.project_name,lambda v:stable_case('YouTube',str(v),q.raw_registry))
                if new:
                    q.data=pd.concat([q.data,pd.DataFrame(new)],ignore_index=True); commit('Impor untuk coding blind tanpa model')
                else: st.info('Tidak ada ID baru')
        st.dataframe(pd.DataFrame(s['logs']))
    elif menu=='23':
        st.header('Preprocessing & Sentiment Engines')
        rows=corpus(); st.metric('Korpus unik',len(rows))
        st.caption('Teks analisis merupakan salinan anonim. Transformer memakai minimal cleaning, InSet memakai token normalisasi. Skor nol tanpa match bukan opini netral.')
        with st.form('lex11'):
            choices=st.text_area('Resolusi konflik JSON (sumber bobot, bukan angka baru)','{"bagus":"positive"}')
            pos=st.file_uploader('positive.tsv (opsional)',type=['tsv'])
            neg=st.file_uploader('negative.tsv (opsional)',type=['tsv'])
            if st.form_submit_button('Muat InSet asli'):
                try:
                    ch=json.loads(choices)
                    if not isinstance(ch,dict) or any(v not in ['positive','negative'] for v in ch.values()): raise ValueError()
                    if bool(pos)!=bool(neg): raise ValueError('Unggah kedua file')
                    fetch=(lambda url:pos.getvalue() if url.endswith('positive.tsv') else neg.getvalue()) if pos else None
                    s['lexicon']=r.load_inset(ch,fetch); commit('InSet loaded')
                except Exception as e: st.error('Gagal memuat InSet: '+type(e).__name__)
        if s['lexicon']:
            st.write('Entri:',len(s['lexicon']['weights']),'Konflik:',len(s['lexicon']['conflicts']))
            st.download_button('Konflik lexicon JSON',json.dumps(s['lexicon']['conflicts'],ensure_ascii=False),'conflicts.json')
        with st.form('run11'):
            mode=st.selectbox('Mode',['InSet','Transformer','Comparative','Hybrid'])
            stop=st.checkbox('Stopword (InSet saja)'); stem=st.checkbox('Stemming (InSet saja)')
            slang=st.text_area('Kamus slang JSON (opsional)','{}')
            window=st.number_input('Scope negasi',1,5,3)
            threshold=st.slider('Ambang hybrid fallback',.5,1.,.8)
            revision=st.text_input('Model revision (opsional commit hash)')
            if st.form_submit_button('Jalankan analisis',disabled=not rows):
                try:
                    config=dict(mode=mode,stop=stop,stem=stem,slang=json.loads(slang),window=int(window),threshold=threshold,revision=revision or None,model=r.MODEL)
                    with st.spinner('Analisis…'): run=r.run_analysis(rows,config,s['lexicon'])
                    run['protocol']=dict(s['protocol']); run['packages']=r.manifest(run,s['protocol'])['packages']; s['runs'].append(run); commit('Run '+run['id'])
                except Exception as e: st.error('Analisis tidak selesai: '+type(e).__name__+'; periksa konfigurasi/dependency/model')
        if s['runs']:
            run=s['runs'][-1]; d=pd.DataFrame(run['results']); st.dataframe(d.head(100)); csv_download('Ekspor hasil analisis',d,'analysis_results.csv')
            if 'matched_tokens' in d:
                st.write('Coverage token:',float(d.matched_tokens.sum()/max(1,d.token_count.sum())),'Coverage komentar:',float((~d.no_lexicon_match).mean()))
            for field in ['inset_label','transformer_label','hybrid_label']:
                if field in d: st.subheader(field); st.bar_chart(d[field].value_counts())
            if 'agreement' in d: st.write('Agreement (dengan match):',float(d.agreement.mean()))
            st.write('EDA panjang teks',d.raw_text.str.len().describe())
            for field in ['overall','Positif','Negatif']:
                group=d if field=='overall' else d[d.get('inset_label',d.get('transformer_label'))==field]
                counts=r.Counter(w for x in group.processed_text for w in x.split())
                st.subheader('Frekuensi '+field); st.dataframe(pd.DataFrame(counts.most_common(30),columns=['word','count']))
                if counts:
                    from wordcloud import WordCloud
                    st.image(WordCloud(width=900,height=400,background_color='white',random_state=42).generate_from_frequencies(counts).to_array())
                else: st.caption('Kategori kosong')
    elif menu=='24':
        st.header('Human validation & scientific evaluation')
        st.caption('Anotasi blind tidak menampilkan hasil model. Dua coder independen tetap tersedia di menu 02 untuk data legacy; validasi owner di sini bukan reliabilitas antarcoder.')
        if not s['runs']: st.info('Jalankan analisis dahulu'); return
        run=s['runs'][-1]; rows=run['results']; n=st.number_input('Ukuran sampel',1,max(1,len(rows)),min(100,len(rows))); seed=st.number_input('Seed',0,999999,42)
        strata=st.checkbox('Stratifikasi berimbang (bukan estimasi populasi tanpa bobot)')
        field='inset_label' if 'inset_label' in rows[0] else 'transformer_label'
        if st.button('Buat sampel'):
            ids=r.sample(rows,int(n),int(seed),strata,field); s['samples'].append(dict(run=run['id'],ids=ids,seed=int(seed),stratified=strata,field=field)); commit('Sampel validasi')
        samples=[x for x in s['samples'] if x['run']==run['id']]
        if not samples: return
        sample=samples[-1]; selected=[x for x in rows if x['ID'] in sample['ids']]
        ann=s['annotations'].setdefault(run['id'],{})
        blind=pd.DataFrame([dict(ID=x['ID'],raw_text=x['raw_text'],human_label=ann.get(x['ID'],{}).get('label',''),notes=ann.get(x['ID'],{}).get('notes','')) for x in selected])
        csv_download('Unduh sampel blind',blind,'validation_sample_blind.csv')
        with st.form('annot11'):
            ed=st.data_editor(blind,disabled=['ID','raw_text'],column_config={'human_label':st.column_config.SelectboxColumn(options=['']+r.HUMAN)},hide_index=True)
            if st.form_submit_button('Simpan label manual'):
                for x in ed.to_dict('records'):
                    if x['human_label'] in r.HUMAN: ann[x['ID']]=dict(label=x['human_label'],notes=x['notes'],at=r.now(),actor=q.cloud_user)
                    else: ann.pop(x['ID'],None)
                commit('Anotasi manusia')
        if st.checkbox('Tampilkan evaluasi setelah anotasi (mengakhiri blind review)'):
            for field in ['inset_label','transformer_label','hybrid_label']:
                if field not in rows[0]: continue
                metric=r.evaluation(selected,ann,field); st.subheader(field); st.write('N dievaluasi / memenuhi syarat (3 kelas):',metric['n'],metric['eligible'])
                if metric['n']:
                    st.metric('Accuracy',metric['accuracy']); st.dataframe(pd.DataFrame(metric['report']).T); st.dataframe(pd.DataFrame(metric['matrix'],index=r.LABELS,columns=r.LABELS)); st.dataframe(pd.DataFrame(metric['errors']))
                    csv_download('Ekspor kesalahan '+field,pd.DataFrame(metric['errors']),field+'_errors.csv')
    elif menu=='25':
        st.header('Contextual netnography')
        st.caption('Pengodean manual berbasis codebook dan konteks thread. Tidak ada inferensi narasi otomatis. Gunakan menu 02/08 untuk workflow lama.')
        rows=corpus()
        if not rows: return
        ids={x['ID']:x for x in rows}; ident=st.selectbox('Komentar',list(ids),format_func=lambda x:ids[x]['Komentar'][:100]); x=ids[ident]
        st.write(x['Komentar']); parent=ids.get(x['Parent_ID'])
        if parent: st.caption('Komentar induk'); st.write(parent['Komentar'])
        current=s['context'].get(ident,{})
        with st.form('context11'):
            pol=st.selectbox('Polaritas',['']+r.HUMAN,index=(['']+r.HUMAN).index(current.get('polarity','')))
            fields={k:st.text_area(label,current.get(k,'')) for k,label in [('targets','Objek sentimen (multi)'),('themes','Tema (pisahkan titik koma)'),('narrative','Konfigurasi narasi'),('contestation','Fungsi kontestasi'),('meaning','Interpretasi makna kolektif / memo'),('evidence','Bukti dan alasan coding')]}
            approved=st.checkbox('Saya telah memeriksa sesuai codebook',current.get('validated',False))
            if st.form_submit_button('Simpan kode'):
                if approved and (not pol or not fields['evidence'].strip()): st.error('Polaritas dan bukti wajib')
                else:
                    s['context'][ident]=dict(polarity=pol,**fields,validated=approved,actor=q.cloud_user,at=r.now()); commit('Context coding')
        table=pd.DataFrame([dict(ID=k,**v) for k,v in s['context'].items()]); st.dataframe(table)
        if not table.empty:
            valid=table[table.validated]; matrix=[]
            for x in valid.to_dict('records'):
                for theme in set(t.strip() for t in x['themes'].split(';') if t.strip()): matrix.append(dict(theme=theme,polarity=x['polarity'],ID=x['ID']))
            if matrix: st.dataframe(pd.crosstab(pd.DataFrame(matrix).theme,pd.DataFrame(matrix).polarity))
            csv_download('Ekspor coding',table,'contextual_coding.csv')
    elif menu=='26':
        st.header('Reproducibility & evidence export')
        st.warning('Paket privat berisi teks anonim yang masih dapat ditelusuri. Jangan unggah publik tanpa pemeriksaan etika dan kebijakan API.')
        if not s['runs']: st.info('Belum ada run'); return
        run=s['runs'][-1]; manifest=r.manifest(run,s['protocol']); st.json(manifest)
        output=io.BytesIO()
        with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
            # JSON preserves exact source; CSV escapes formulas.
            z.writestr('lexicon_snapshot.json',json.dumps(run.get('lexicon_snapshot',{}),ensure_ascii=False))
            z.writestr('analysis_results.json',json.dumps(run['results'],ensure_ascii=False))
            d=pd.DataFrame(run['results'])
            for c in d: d[c]=d[c].map(lambda x:"'"+x if isinstance(x,str) and x.startswith(('=','+','-','@','\t','\r')) else x)
            z.writestr('analysis_results.csv',d.to_csv(index=False))
            z.writestr('research_metadata.json',json.dumps({k:s[k] for k in ['screening','logs','samples','annotations','context']},ensure_ascii=False))
            z.writestr('reproducibility.ipynb',r.notebook(run,run.get('lexicon_snapshot',{})))
        st.download_button('Unduh paket penelitian privat',output.getvalue(),'research_package.zip')
        st.info('Menu 10–20 mempertahankan publication builder/journal compliance asli. Hasil run baru tidak otomatis dianggap temuan tervalidasi; gunakan bukti dan catatan metode saat menulis.')
