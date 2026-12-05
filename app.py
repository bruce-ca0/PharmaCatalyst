"""BioCatalyst desktop application. Python 3.10+, Tkinter, standard library."""
import csv, datetime as dt, json, os, queue, threading, uuid, webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
import sources as src
import providers
import option_data
import research as research
from research_ui import ResearchUI

STARTER = '''ABBV|AbbVie|AbbVie
AMGN|Amgen|Amgen
GILD|Gilead Sciences|Gilead Sciences
REGN|Regeneron Pharmaceuticals|Regeneron Pharmaceuticals
VRTX|Vertex Pharmaceuticals|Vertex Pharmaceuticals
BIIB|Biogen|Biogen
MRNA|Moderna|Moderna
BNTX|BioNTech|BioNTech
ALNY|Alnylam Pharmaceuticals|Alnylam Pharmaceuticals
IONS|Ionis Pharmaceuticals|Ionis Pharmaceuticals
BMRN|BioMarin Pharmaceutical|BioMarin Pharmaceutical
INCY|Incyte|Incyte Corporation;Incyte
EXEL|Exelixis|Exelixis
NBIX|Neurocrine Biosciences|Neurocrine Biosciences
SRPT|Sarepta Therapeutics|Sarepta Therapeutics
ACAD|Acadia Pharmaceuticals|Acadia Pharmaceuticals
CRSP|CRISPR Therapeutics|CRISPR Therapeutics
NTLA|Intellia Therapeutics|Intellia Therapeutics
BEAM|Beam Therapeutics|Beam Therapeutics
RXRX|Recursion Pharmaceuticals|Recursion Pharmaceuticals
VKTX|Viking Therapeutics|Viking Therapeutics
MDGL|Madrigal Pharmaceuticals|Madrigal Pharmaceuticals
BCRX|BioCryst Pharmaceuticals|BioCryst Pharmaceuticals
ARWR|Arrowhead Pharmaceuticals|Arrowhead Pharmaceuticals
PTCT|PTC Therapeutics|PTC Therapeutics
KROS|Keros Therapeutics|Keros Therapeutics
RCKT|Rocket Pharmaceuticals|Rocket Pharmaceuticals
TGTX|TG Therapeutics|TG Therapeutics
AXSM|Axsome Therapeutics|Axsome Therapeutics
XENE|Xenon Pharmaceuticals|Xenon Pharmaceuticals
IMVT|Immunovant|Immunovant
SNDX|Syndax Pharmaceuticals|Syndax Pharmaceuticals
KYMR|Kymera Therapeutics|Kymera Therapeutics
FATE|Fate Therapeutics|Fate Therapeutics
PRTA|Prothena|Prothena
SANA|Sana Biotechnology|Sana Biotechnology
'''
# A starter research list, not a real-time listing universe. SEC verifies mappings during SEC scan.
def parse_watchlist(text):
    out={}
    for i,line in enumerate(text.splitlines(),1):
        if not line.strip() or line.lstrip().startswith('#'): continue
        fields=[x.strip() for x in line.split('|')]
        if len(fields)!=3 or not all(fields): raise ValueError(f'Line {i}: expected TICKER | Company | Sponsor alias;Other alias')
        ticker,name,aliases=fields; ticker=ticker.upper()
        if ticker in out: raise ValueError(f'Line {i}: duplicate ticker {ticker}')
        out[ticker]={'ticker':ticker,'name':name,'aliases':[a.strip() for a in aliases.split(';') if a.strip()]}
    if not out: raise ValueError('Enter at least one company.')
    return list(out.values())

def data_dir():
    if os.getenv('BIOCATALYST_HOME'): return Path(os.environ['BIOCATALYST_HOME'])
    if os.name=='nt': return Path(os.getenv('LOCALAPPDATA',str(Path.home())))/'BioCatalyst'
    return Path.home()/'.biocatalyst'

class Store:
    def __init__(self,folder):
        self.folder=Path(folder); self.folder.mkdir(parents=True,exist_ok=True); self.path=self.folder/'data.json'
        self.data={'watchlist':parse_watchlist(STARTER),'events':{},'manual':{},'review':{},'status':{},'history':{},'changes':[],'seen_changes':0,'directory':[],'financials':{},'market':{},'prices':{},'actual':{},'forecasts':{},'straddles':{},'yahoo_profiles':{},'confirmed':{},'ir_feeds':{},'settings':{'provider':'Yahoo Finance','ib_port':7497,'email':'','days':180,'auto':False,'ct':True,'fda':True,'sec':False,'filings':8}}
        self.load_error=''
        if self.path.exists():
            try:
                loaded=json.loads(self.path.read_text(encoding='utf-8'))
                for k,v in loaded.items():
                    if k=='settings': self.data[k].update(v)
                    elif k in self.data: self.data[k]=v
            except Exception as e: self.load_error=str(e); self.path.rename(self.folder/('data-corrupt-'+uuid.uuid4().hex+'.json'))
        # Migrate version 1 cache without changing user review flags or watchlist.
        for items in self.data['events'].values():
            for e in items:
                self.data['history'].setdefault(e['id'],dict(event=e,first_seen=e['checked'],last_seen=e['checked'],active=True,versions=[]))
        for e in self.data['manual'].values():
            self.data['history'].setdefault(e['id'],dict(event=e,first_seen=e['checked'],last_seen=e['checked'],active=True,versions=[]))
    def save(self):
        tmp=self.path.with_suffix('.tmp'); tmp.write_text(json.dumps(self.data,indent=2,ensure_ascii=False),encoding='utf-8'); tmp.replace(self.path)
    def replace(self,key,events):
        research.archive_snapshot(self.data,key,events); self.data['events'][key]=events; self.data['status'][key]={'ok':True,'time':src.stamp(),'message':f'{len(events)} events'}; self.save()
    def fail(self,key,error):
        self.data['status'][key]={'ok':False,'time':src.stamp(),'message':str(error)}; self.save()
    def all_events(self):
        valid={c['ticker'] for c in self.data['watchlist']}; out={}
        for items in self.data['events'].values():
            for e in items:
                if e['ticker'] in valid or e['ticker']=='—': out[e['id']]=e
        out.update(self.data['manual']); return list(out.values())

KINDS=['PDUFA candidate','FDA advisory committee','Trial readout candidate','NDA/BLA submission candidate','Conference presentation candidate','Trial primary completion','PDUFA date','Trial readout','NDA/BLA submission','Conference presentation','Other regulatory milestone','Other']

class App(ResearchUI):
    def __init__(self,root,store):
        self.root=root; self.store=store; self.q=queue.Queue(); self.cancel=threading.Event(); self.running=False; self.visible=[]; self.index={}; self.sort_col='start'; self.reverse=False; self.progress_total=0; self.progress_done=0
        root.title('BioCatalyst 2.0 | Research terminal'); root.geometry('1440x900'); root.minsize(1100,740)
        self.style=ttk.Style(root); self.style.theme_use('clam')
        bg='#edf2f7'; fg='#172b42'; root.configure(bg=bg)
        self.style.configure('.',font=('Segoe UI',11),foreground=fg,background=bg)
        self.style.configure('TFrame',background=bg); self.style.configure('TLabel',background=bg,foreground=fg)
        self.style.configure('TButton',padding=(12,8),background='#ffffff',bordercolor='#d6e0ec',lightcolor='#ffffff',darkcolor='#ffffff'); self.style.map('TButton',background=[('active','#e3edf7'),('disabled','#e8edf2')])
        self.style.configure('Accent.TButton',background='#087d80',foreground='white',font=('Segoe UI',11,'bold'),bordercolor='#087d80',lightcolor='#087d80',darkcolor='#087d80'); self.style.map('Accent.TButton',background=[('active','#09676d'),('disabled','#91aaaf')],foreground=[('disabled','#f3f6f7')])
        self.style.configure('Section.TLabel',font=('Segoe UI',23,'bold'))
        self.style.configure('Treeview',rowheight=36,background='#ffffff',fieldbackground='#ffffff',foreground=fg,bordercolor='#d6e0ec',font=('Segoe UI',10))
        self.style.configure('Treeview.Heading',font=('Segoe UI',10,'bold'),background='#e0e8f2',foreground='#233d57',padding=(8,10),relief='flat'); self.style.map('Treeview',background=[('selected','#b9e4e5')],foreground=[('selected','#102d3d')])
        self.style.configure('TEntry',padding=7,fieldbackground='white'); self.style.configure('TCombobox',padding=6,fieldbackground='white'); self.style.map('TCombobox',fieldbackground=[('readonly','#ffffff')],selectbackground=[('readonly','#ffffff')],selectforeground=[('readonly','#172b42')]); self.style.configure('Horizontal.TProgressbar',troughcolor='#dbe4ee',background='#087d80')
        root.option_add('*Toplevel.background',bg)
        self.search=tk.StringVar(); self.kind=tk.StringVar(value='All types'); self.phase=tk.StringVar(value='All phases'); self.review=tk.StringVar(value='All evidence'); self.window=tk.StringVar(value=str(store.data['settings']['days'])); self.unmapped=tk.BooleanVar(value=False); self.past=tk.BooleanVar(value=False)
        self.build(); self.render(); self.poll_id=self.root.after(120,self.poll); self.auto_id=self.root.after(60_000,self.auto_tick); self.last_auto=dt.datetime.now(); root.protocol('WM_DELETE_WINDOW',self.close)
        if store.load_error: messagebox.showwarning('Local storage','Previous cache could not be read; a backup was saved. '+store.load_error)
    def build(self):
        shell=tk.Frame(self.root,bg='#edf2f7'); shell.pack(fill='both',expand=True)
        sidebar=tk.Frame(shell,bg='#142638',width=212,padx=16,pady=24); sidebar.pack(side='left',fill='y'); sidebar.pack_propagate(False)
        tk.Label(sidebar,text='BIO / CATALYST',fg='#6ee7db',bg='#142638',font=('Segoe UI',11,'bold')).pack(anchor='w')
        tk.Label(sidebar,text='Research terminal',fg='#e7f1f8',bg='#142638',font=('Segoe UI',12),wraplength=180).pack(anchor='w',pady=(5,22))
        def nav(label,command):
            b=tk.Button(sidebar,text=label,command=command,anchor='w',bg='#20384d',fg='#f1f6fb',activebackground='#087d80',activeforeground='white',relief='flat',bd=0,padx=12,pady=10,font=('Segoe UI',10)); b.pack(fill='x',pady=3); return b
        tk.Label(sidebar,text='WORKSPACE',bg='#142638',fg='#9cb5c9',font=('Segoe UI',9,'bold')).pack(anchor='w',pady=(0,5))
        self.watch_btn=nav('Watchlist',self.watchlist)
        self.discovery_btn=nav('Company discovery',self.discovery)
        nav('Company research',self.company_research)
        nav('Catalyst archive',self.history_window)
        self.change_btn=nav('Catalyst changes (0)',self.changes_window)
        tk.Label(sidebar,text='DATA & SOURCES',bg='#142638',fg='#9cb5c9',font=('Segoe UI',9,'bold')).pack(anchor='w',pady=(22,5))
        self.ir_btn=nav('Investor relations feeds',self.ir_feeds)
        self.settings_btn=nav('Settings',self.settings)
        nav('Source health',self.health)
        tk.Label(sidebar,text='VERSION 2.0\nLocal research workspace',bg='#142638',fg='#9cb5c9',font=('Segoe UI',9),justify='left').pack(side='bottom',anchor='w')
        main=ttk.Frame(shell,padding=(22,18)); main.pack(side='left',fill='both',expand=True)
        ttk.Label(main,text='Catalyst calendar',style='Section.TLabel').pack(anchor='w')
        ttk.Label(main,text='Upcoming clinical and regulatory milestones • source-linked research',foreground='#536b83').pack(anchor='w',pady=(2,14))
        toolbar=ttk.Frame(main); toolbar.pack(fill='x',pady=(0,14))
        self.refresh_btn=ttk.Button(toolbar,text='Refresh sources',style='Accent.TButton',command=self.refresh); self.refresh_btn.pack(side='left',padx=(0,6))
        self.stop_btn=ttk.Button(toolbar,text='Stop',command=self.cancel.set,state='disabled'); self.stop_btn.pack(side='left',padx=3)
        ttk.Button(toolbar,text='Export CSV',command=self.export).pack(side='right',padx=3)
        ttk.Button(toolbar,text='+ Add catalyst',command=lambda:self.manual()).pack(side='right',padx=3)
        self.metrics=ttk.Frame(main); self.metrics.pack(fill='x',pady=(0,12)); self.metric_labels=[]
        for label in ('VISIBLE EVENTS','COMPANIES WATCHED','REGULATORY EVENTS','UNSEEN CHANGES'):
            f=tk.Frame(self.metrics,bg='white',highlightbackground='#d8e1eb',highlightthickness=1,padx=12,pady=11); f.pack(side='left',fill='both',expand=True,padx=(0,8)); tk.Label(f,text=label,bg='white',fg='#52667c',font=('Segoe UI',9,'bold')).pack(anchor='w'); v=tk.Label(f,text='0',bg='white',fg='#142b43',font=('Segoe UI',22,'bold')); v.pack(anchor='w'); self.metric_labels.append(v)
        filters=ttk.Frame(main); filters.pack(fill='x',pady=(0,8))
        ttk.Label(filters,text='Search').pack(side='left'); ttk.Entry(filters,textvariable=self.search,width=15).pack(side='left',padx=(5,10)); self.search.trace_add('write',lambda *_:self.render())
        for var,values,width in [(self.kind,['All types']+KINDS,18),(self.phase,['All phases','Phase 1','Phase 2','Phase 3','Phase 4','Unspecified'],10),(self.review,['All evidence','Needs review','Reviewed','Registry','Official','Manual','Dismissed'],11),(self.window,['30','60','90','180','365','730'],6)]:
            box=ttk.Combobox(filters,textvariable=var,values=values,width=width,state='readonly'); box.pack(side='left',padx=3); box.bind('<<ComboboxSelected>>',lambda _:self.render())
        ttk.Label(filters,text='days').pack(side='left'); filter2=ttk.Frame(main); filter2.pack(fill='x',pady=(0,5)); ttk.Checkbutton(filter2,text='Show unmapped FDA meetings',variable=self.unmapped,command=self.render).pack(side='left',padx=5); ttk.Checkbutton(filter2,text='Include past cached / manual events',variable=self.past,command=self.render).pack(side='left',padx=4)
        self.hist_only=tk.BooleanVar()
        ttk.Checkbutton(filter2,text='Historical estimates only',variable=self.hist_only,command=self.render).pack(side='left')
        ttk.Button(toolbar,text='Option quote',command=self.option_quote).pack(side='left')
        ttk.Button(toolbar,text='Verify date',command=self.verify_date).pack(side='left')
        warning=ttk.Label(main,text='Registry completion is not a results release. Disclosure candidates and sponsor mappings require review.',foreground='#52667c',wraplength=820); warning.pack(side='bottom',anchor='w',pady=(5,0))
        footer=ttk.Frame(main); footer.pack(side='bottom',fill='x',pady=(6,0)); self.status=ttk.Label(footer,text='Ready. Refresh sources to retrieve live events.'); self.status.pack(side='left',fill='x',expand=True); self.bar=ttk.Progressbar(footer,length=130,mode='determinate'); self.bar.pack(side='right')
        pan=ttk.Panedwindow(main,orient='vertical'); pan.pack(fill='both',expand=True)
        table=ttk.Frame(pan); pan.add(table,weight=4)
        self.columns=('timing','ticker','kind','phase','confidence','impact','title','company','source'); self.tree=ttk.Treeview(table,columns=self.columns,show='headings',selectmode='browse'); self.tree.grid(row=0,column=0,sticky='nsew'); table.rowconfigure(0,weight=1); table.columnconfigure(0,weight=1)
        for col,label,width in zip(self.columns,['Date / window','Ticker','Catalyst','Phase','Evidence / status','Est. price impact','Event / asset','Company','Source'],[215,66,185,75,210,195,300,180,130]):
            self.tree.heading(col,text=label,command=lambda c=col:self.sort(c)); self.tree.column(col,width=width,minwidth=45,stretch=col=='title')
        sy=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview); sy.grid(row=0,column=1,sticky='ns'); sx=ttk.Scrollbar(table,orient='horizontal',command=self.tree.xview); sx.grid(row=1,column=0,sticky='ew'); self.tree.configure(yscrollcommand=sy.set,xscrollcommand=sx.set,displaycolumns=self.columns[:7]); self.tree.tag_configure('odd',background='#f4f7fb'); self.tree.bind('<<TreeviewSelect>>',lambda _:self.details()); self.tree.bind('<Double-1>',lambda _:self.open_source())
        detail=ttk.Frame(pan,padding=(0,9)); pan.add(detail,weight=2); actions=ttk.Frame(detail); actions.pack(fill='x'); self.detail_title=ttk.Label(actions,text='Select an event to inspect the source',font=('Segoe UI',12,'bold')); self.detail_title.pack(anchor='w',pady=(0,6)); actionbar=ttk.Frame(detail); actionbar.pack(fill='x')
        for text,cmd in [('Open source',self.open_source),('Mark reviewed',lambda:self.mark('Reviewed')),('Dismiss',lambda:self.mark('Dismissed')),('Reset review',lambda:self.mark('')),('Edit / delete manual',self.edit_manual)]: ttk.Button(actionbar,text=text,command=cmd).pack(side='left',padx=(0,4))
        body=ttk.Frame(detail); body.pack(fill='both',expand=True,pady=(6,0)); self.detail=tk.Text(body,height=5,wrap='word',font=('Segoe UI',11),bg='white',fg='#17283c',relief='flat',padx=10,pady=8); sb=ttk.Scrollbar(body,command=self.detail.yview); sb.pack(side='right',fill='y'); self.detail.pack(side='left',fill='both',expand=True); self.detail.configure(state='disabled',yscrollcommand=sb.set)
    def selected(self):
        selection=self.tree.selection(); return self.index.get(selection[0]) if selection else None
    def sort(self,col):
        col='start' if col=='timing' else col; self.reverse=not self.reverse if self.sort_col==col else False; self.sort_col=col; self.render()
    def render(self):
        prior=self.selected(); today=src.today().isoformat(); end=(src.today()+dt.timedelta(days=int(self.window.get()))).isoformat(); search=self.search.get().lower().split(); kind=self.kind.get(); phase=self.phase.get(); mode=self.review.get(); review=self.store.data['review']; events=[]
        history = research.impact_history(self.store.data)
        new_snapshots = False
        for e in self.store.all_events():
            impact=research.price_impact(e,history)
            ident=e['id']
            quote=self.store.data['straddles'].get(ident)
            if (impact['impact']=='Insufficient history' and quote and quote['ticker']==e['ticker']
                    and quote['expiry']>=max(today,e['end']) and e['end']>=today):
                magnitude=50*(quote['bid']+quote['ask'])/quote['spot']
                impact=dict(impact=f'{magnitude:.1f}% to expiry',impact_pct=magnitude,
                            impact_basis=f"Saved {quote.get('source','manual')} ATM straddle midpoint divided by spot. "
                            f"Covers all price movement through {quote['expiry']}. Quote: {quote['stamp']}. "
                            +impact['impact_basis'])
            if e['start']>today and ident not in self.store.data['actual'] and ident not in self.store.data['forecasts'] and impact['impact_pct'] is not None:
                self.store.data['forecasts'][ident]=dict(impact,asof=today)
                new_snapshots=True
            if self.hist_only.get() and 'historical' not in impact['impact']: continue
            state=review.get(e['id'],''); conf=e['confidence']; hay=' '.join(str(e.get(k,'')) for k in ('ticker','company','title','evidence','kind','phase')).lower()
            if e['start']>end or (not self.past.get() and e['end']<today): continue
            if not self.unmapped.get() and e['ticker']=='—': continue
            if kind!='All types' and e['kind']!=kind: continue
            if phase!='All phases' and ((phase=='Unspecified' and e['phase']) or (phase!='Unspecified' and phase not in e['phase'])): continue
            if not all(x in hay for x in search): continue
            if state=='Dismissed' and mode!='Dismissed': continue
            if mode=='Dismissed' and state!='Dismissed': continue
            if mode=='Reviewed' and state!='Reviewed': continue
            if mode=='Needs review' and (state or not ('review' in conf.lower() or 'verify' in conf.lower())): continue
            if mode in ('Registry','Official','Manual') and not conf.startswith(mode): continue
            schedule = ('Registry milestone' if e['kind']=='Trial primary completion' else
                        'Guidance window' if e['start']!=e['end'] else
                        'Company-confirmed' if self.store.data['confirmed'].get(ident,{}).get('date')==e['start'] else
                        'Official date' if conf.startswith('Official') else 'Exact date · verify')
            events.append(dict(e, **impact, schedule=schedule, option=self.quote_summary(e)))
        if new_snapshots: self.store.save()
        events.sort(key=lambda e:((e['impact_pct'] if e['impact_pct'] is not None else -1) if self.sort_col == 'impact' else str(e.get(self.sort_col,'')).lower(),e['ticker'],e['title']),reverse=self.reverse); self.visible=events; self.index={}
        self.tree.delete(*self.tree.get_children())
        for i,e in enumerate(events):
            key=str(i); self.index[key]=e; state=review.get(e['id'],''); values=[e[x] for x in self.columns]; values[0]=e['timing']+' · '+e['schedule']; values[4]=state+' | '+e['confidence'] if state else e['confidence']; self.tree.insert('','end',iid=key,values=values,tags=('odd',) if i%2 else ())
            if prior and prior['id']==e['id']: self.tree.selection_set(key)
        for label,value in zip(self.metric_labels,[len(events),len(self.store.data['watchlist']),sum('PDUFA' in e['kind'] or 'advisory' in e['kind'] or 'NDA/BLA' in e['kind'] for e in events),max(0,len(self.store.data['changes'])-self.store.data['seen_changes'])]): label.configure(text=str(value))
        self.change_btn.configure(text=f"Catalyst changes ({max(0,len(self.store.data['changes'])-self.store.data['seen_changes'])})")
        self.details()
    def details(self):
        e=self.selected(); self.detail.configure(state='normal'); self.detail.delete('1.0','end'); self.detail_title.configure(text=(e['ticker']+'  |  '+e['kind']) if e else 'Select an event to inspect the source')
        if e: self.detail.insert('1.0',f"{e['title']}\n{e['company']}  •  {e['timing']}  •  {e['confidence']}\nSchedule: {e['schedule']} {self.store.data['confirmed'].get(e['id'],{}).get('url','') if e['schedule']=='Company-confirmed' else ''}\nOptions: {e['option']}\nEstimated price impact: {e['impact']}  •  {e['impact_basis']}\nDate bounds: {e['start']} to {e['end']}  |  Retrieved: {e['checked']}\nSource: {e['url']}\n\n{e['evidence']}")
        elif not self.visible: self.detail.insert('1.0','No events match the current filters. Refresh public sources, broaden filters, enable unmapped FDA notices, or add a catalyst manually. No sample events are presented as live data.')
        self.detail.configure(state='disabled')
    def verify_date(self):
        e=self.selected()
        if not e or e['start']!=e['end'] or e['kind']=='Trial primary completion':
            return messagebox.showinfo('Verify date','Select an exact public announcement date.')
        url=simpledialog.askstring('Verify company schedule','Company announcement URL confirming '+e['timing'])
        if not url: return
        if not url.startswith(('https://','http://')): return messagebox.showerror('Source','Enter a web URL.')
        self.store.data['confirmed'][e['id']]=dict(date=e['start'],url=url)
        self.store.save()
        self.render()

    def option_quote(self):
        e=self.selected()
        if not e or e['ticker']=='—': return messagebox.showinfo('Option quote','Select a mapped catalyst.')
        w,p=self.research_window('Option quote · '+e['ticker'],'740x460')
        ttk.Label(p,text='Fetch the nearest-strike call and put at the first expiry strictly after '+e['end']+'.').pack(anchor='w')
        provider=self.store.data['settings']['provider']
        ttk.Label(p,text='Source: '+provider+' (change in Settings)').pack(anchor='w')
        auth=ttk.Frame(p)
        if provider=='Tradier': auth.pack(anchor='w')
        env=tk.StringVar(value=getattr(self,'quote_env','Sandbox'))
        ttk.Combobox(auth,textvariable=env,values=('Sandbox','Production'),state='readonly').pack(anchor='w',pady=8)
        ttk.Label(auth,text='Tradier API token for the selected environment (kept in memory for this session)').pack(anchor='w')
        credentials=getattr(self,'quote_tokens',{})
        token=tk.StringVar()
        def select_token(*_):
            key='TRADIER_SANDBOX_TOKEN' if env.get()=='Sandbox' else 'TRADIER_TOKEN'
            token.set(credentials.get(env.get(),os.getenv(key,'')))
        env.trace_add('write',select_token)
        select_token()
        ttk.Entry(auth,textvariable=token,show='*',width=52).pack(anchor='w',pady=6)
        status=tk.StringVar()
        if provider=='Yahoo Finance': self.yahoo_setup(p,w,status)
        preview=tk.StringVar(value=self.quote_summary(e))
        def fetch():
            secret=token.get().strip()
            if provider=='Tradier' and not secret:
                status.set('Enter your Tradier API token to fetch quotes.')
                return
            mode=env.get()
            def done(q):
                credentials[mode]=secret
                self.quote_tokens=credentials
                self.quote_env=mode
                self.store.data['straddles'][e['id']]=q
                self.store.save()
                self.render()
                preview.set(self.quote_summary(e))
            def lookup():
                if provider=='Yahoo Finance': return providers.yahoo_quote(e['ticker'],e['end'])
                if provider=='IBKR': return providers.ibkr_quote(e['ticker'],e['end'],self.store.data['settings']['ib_port'])
                return option_data.lookup(e['ticker'],e['end'],secret,mode=='Sandbox')
            self.research_job(w,button,status,lookup,done)
        button=ttk.Button(p,text='Fetch online quote',command=fetch,style='Accent.TButton')
        button.pack(anchor='w',pady=6)
        ttk.Label(p,textvariable=status,wraplength=650).pack(anchor='w')
        ttk.Label(p,textvariable=preview,wraplength=650).pack(anchor='w',pady=12)
        ttk.Button(p,text='Enter manually',command=lambda:(w.destroy(),self.manual_option(e))).pack(anchor='w')

    def manual_option(self,e):
        raw=simpledialog.askstring('ATM straddle · '+e['ticker'],
            'Enter a manually observed ATM call and put with the same strike and expiry.\n'
            'Expiry YYYY-MM-DD, quote time ISO with UTC offset, spot, strike, call bid, call ask, put bid, put ask')
        if not raw: return
        try:
            expiry,stamp,*legs=[v.strip() for v in raw.split(',')]
            spot,strike,cb,ca,pb,pa=map(float,legs)
            if (dt.date.fromisoformat(expiry).isoformat()<e['end'] or
                dt.datetime.fromisoformat(stamp).utcoffset() is None or
                dt.datetime.fromisoformat(stamp).date()>dt.date.fromisoformat(expiry) or
                dt.datetime.fromisoformat(stamp)>dt.datetime.now(dt.timezone.utc) or
                not all(research.math.isfinite(x) for x in (spot,strike,cb,ca,pb,pa)) or
                min(spot,strike)<=0 or not (0<=cb<=ca and 0<=pb<=pa)):
                raise ValueError('Check coverage, timestamp and bid/ask prices.')
        except ValueError as ex: return messagebox.showerror('Invalid option quote',str(ex))
        self.store.data['straddles'][e['id']]=dict(expiry=expiry,stamp=stamp,spot=spot,strike=strike,bid=cb+pb,ask=ca+pa,ticker=e['ticker'])
        self.store.save()
        self.render()

    def quote_summary(self,e):
        q=self.store.data['straddles'].get(e['id'])
        if not q or q['ticker']!=e['ticker']: return 'No saved quote'
        if q['expiry']<e['end']: return 'Quote expiry no longer covers schedule'
        legs=q.get("legs")
        detail=(f" · call {legs['call']['bid']:g}/{legs['call']['ask']:g} · put {legs['put']['bid']:g}/{legs['put']['ask']:g}" if legs else "")
        for kind,leg in (legs or {}).items():
            if 'iv' in leg:
                iv=leg['iv']
                detail+=f" · {kind} IV {format(iv,'.1%') if iv is not None else '—'}, volume {leg['volume']}, OI {leg['open_interest']}"
        return (f"{q.get('source','Manual')} · {50*(q['bid']+q['ask'])/q['spot']:.1f}% expiry-level move · expires {q['expiry']} · "
                f"strike {q['strike']:g} · spot {q['spot']:g} · combined bid/ask {q['bid']:g}/{q['ask']:g} · quoted {q['stamp']}{detail}")

    def open_source(self):
        e=self.selected()
        if e and e['url'].startswith(('https://','http://')): webbrowser.open(e['url'])
        elif e: messagebox.showinfo('Source','No web source attached.')
    def mark(self,state):
        e=self.selected()
        if not e: return
        if state: self.store.data['review'][e['id']]=state
        else: self.store.data['review'].pop(e['id'],None)
        self.store.save(); self.render()
    def modal(self,title,size='650x450'):
        w=tk.Toplevel(self.root); w.title(title); w.geometry(size); w.transient(self.root); w.grab_set(); return w
    def watchlist(self):
        w=self.modal('Watchlist • ticker | company | registry sponsor aliases','720x650'); ttk.Label(w,text='One company per line. Use semicolons between sponsor aliases.\nStarter entries are not a verified current listing universe. Use SEC scan to check ticker mappings.',padding=10).pack(anchor='w'); t=tk.Text(w,wrap='none',font=('Consolas',10)); t.pack(fill='both',expand=True,padx=10,pady=5); t.insert('1.0','\n'.join(c['ticker']+'|'+c['name']+'|'+';'.join(c['aliases']) for c in self.store.data['watchlist']))
        def save():
            try: self.store.data['watchlist']=parse_watchlist(t.get('1.0','end')); self.store.save(); self.render(); w.destroy()
            except Exception as e: messagebox.showerror('Invalid watchlist',str(e),parent=w)
        ttk.Button(w,text='Save watchlist',command=save,style='Accent.TButton').pack(pady=10)
    def settings(self):
        w=self.modal('Source and refresh settings','740x660'); p=ttk.Frame(w,padding=18); p.pack(fill='both',expand=True); s=self.store.data['settings']; vals={}
        ttk.Label(p,text='Stock and option quote provider').pack(anchor='w')
        vals['provider']=tk.StringVar(value=s['provider'])
        ttk.Combobox(p,textvariable=vals['provider'],values=('Yahoo Finance','IBKR','Tradier'),state='readonly').pack(anchor='w')
        ttk.Label(p,text='Local IBKR socket port').pack(anchor='w')
        vals['ib_port']=tk.StringVar(value=str(s['ib_port']))
        ttk.Entry(p,textvariable=vals['ib_port'],width=8).pack(anchor='w')
        for key,label in [('ct','ClinicalTrials.gov — primary completion milestones'),('fda','FDA — advisory committee calendar'),('sec','SEC EDGAR — disclosure candidate extraction (slower)'),('auto','Refresh every 6 hours while this application is open')]:
            v=tk.BooleanVar(value=s[key]); vals[key]=v; ttk.Checkbutton(p,text=label,variable=v).pack(anchor='w',pady=6)
        for key,label in [('email','SEC contact email (required only for SEC access)'),('days','Retrieval horizon in days (30–730)'),('filings','Maximum recent filings per ticker (1–20)')]:
            ttk.Label(p,text=label).pack(anchor='w',pady=(9,0)); v=tk.StringVar(value=str(s[key])); vals[key]=v; ttk.Entry(p,textvariable=v,width=45).pack(anchor='w',fill='x')
        ttk.Label(p,text='SEC scans recent 240 days, including earnings exhibits.\nContact email stays in local settings and SEC request headers.',foreground='#52667c').pack(anchor='w',pady=10)
        def save():
            try:
                d={k:v.get() for k,v in vals.items()}; d['days']=int(d['days']); d['filings']=int(d['filings']); d['email']=d['email'].strip()
                d['ib_port']=int(d['ib_port'])
                if not 1<=d['ib_port']<=65535: raise ValueError('Invalid IBKR port.')
                if not 30<=d['days']<=730 or not 1<=d['filings']<=20: raise ValueError('Values outside permitted ranges.')
                if d['sec'] and ('@' not in d['email'] or any(c.isspace() for c in d['email'])): raise ValueError('Enter a valid SEC contact email.')
                self.store.data['settings']=d; self.store.save(); self.window.set(str(d['days'])); self.render(); w.destroy()
            except Exception as e: messagebox.showerror('Settings',str(e),parent=w)
        ttk.Button(p,text='Save settings',style='Accent.TButton',command=save).pack(anchor='e')
    def health(self):
        w=self.modal('Source health / last refresh attempts','850x530'); t=tk.Text(w,wrap='word',font=('Consolas',10)); t.pack(fill='both',expand=True,padx=10,pady=10); statuses=self.store.data['status']; t.insert('end','Failed refreshes retain prior cached events. Inspect source dates before relying on them.\n\n')
        if not statuses: t.insert('end','No refresh attempted yet.')
        for k,v in sorted(statuses.items()): t.insert('end',f"{k}  {'OK' if v['ok'] else 'FAILED'}  {v['time']}\n  {v['message']}\n\n")
        t.configure(state='disabled')
    def manual(self,e=None):
        w=self.modal('Add / edit a sourced catalyst','780x760'); p=ttk.Frame(w,padding=15); p.pack(fill='both',expand=True); fields={}
        for key,label in [('ticker','Ticker'),('company','Company'),('kind','Catalyst type'),('title','Event / drug / indication'),('phase','Phase (optional)'),('timing','Date / window: YYYY-MM-DD, YYYY-MM, Q1 2027, H2 2027'),('url','Primary source URL'),('evidence','Source excerpt / notes')]:
            ttk.Label(p,text=label).pack(anchor='w',pady=(7,0)); value=tk.StringVar(value=e.get(key,'') if e else ('PDUFA date' if key=='kind' else '')); fields[key]=value
            if key=='kind': entry=ttk.Combobox(p,textvariable=value,values=KINDS,state='readonly')
            else: entry=ttk.Entry(p,textvariable=value)
            entry.pack(fill='x')
        def save():
            try:
                d={k:v.get().strip() for k,v in fields.items()}; d['ticker']=d['ticker'].upper(); c=next((c for c in self.store.data['watchlist'] if c['ticker']==d['ticker']),None); d['company']=d['company'] or (c['name'] if c else '')
                if not all(d[k] for k in ('ticker','company','title','timing','kind')): raise ValueError('Ticker, company, event, type and date are required.')
                if d['url'] and not d['url'].startswith(('https://','http://')): raise ValueError('Source URL must start with https:// or http://.')
                id=e['id'] if e else 'MANUAL:'+uuid.uuid4().hex; obj=src.event(**d,confidence='Manual / user entered',source='Manual',key=id); research.record_manual(self.store.data,obj); self.store.save(); self.render(); w.destroy()
            except Exception as ex: messagebox.showerror('Invalid event',str(ex),parent=w)
        ttk.Button(p,text='Save catalyst',command=save,style='Accent.TButton').pack(anchor='e',pady=16)
    def edit_manual(self):
        e=self.selected()
        if not e or e['source']!='Manual': messagebox.showinfo('Manual events','Select a manually entered event to edit or delete.'); return
        answer=messagebox.askyesnocancel('Manual event','Yes: edit event\nNo: delete event\nCancel: keep event unchanged')
        if answer is True: self.manual(e)
        elif answer is False and messagebox.askyesno('Confirm deletion','Delete this manually entered catalyst?'):
            self.store.data['manual'].pop(e['id'],None); self.store.data['history'].get(e['id'],{})['active']=False; self.store.data['review'].pop(e['id'],None); self.store.save(); self.render()
    def export(self):
        if not self.visible: messagebox.showinfo('Export','There are no visible events to export.'); return
        path=filedialog.asksaveasfilename(defaultextension='.csv',filetypes=[('CSV','*.csv')],initialfile='biocatalyst_events.csv')
        if not path: return
        cols=['ticker','company','kind','title','phase','timing','start','end','confidence','review','source','url','evidence','checked','impact','impact_pct','impact_basis','schedule','option']
        try:
            with open(path,'w',encoding='utf-8-sig',newline='') as f:
                writer=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore'); writer.writeheader()
                for e in self.visible:
                    row=dict(e,review=self.store.data['review'].get(e['id'],'')); row={k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v) for k,v in row.items()}; writer.writerow(row)
            self.status.configure(text=f'Exported {len(self.visible)} visible events.')
        except Exception as e: messagebox.showerror('Export failed',str(e))
    def refresh(self):
        if self.running or getattr(self,'research_busy',False): return
        s=dict(self.store.data['settings']); companies=list(self.store.data['watchlist']); jobs=[]
        if s['ct']: jobs.extend(('CT:'+c['ticker'],c) for c in companies)
        if s['fda']: jobs.append(('FDA',None))
        if s['sec']: jobs.extend(('SEC:'+c['ticker'],c) for c in companies)
        feeds=dict(self.store.data['ir_feeds']); jobs.extend(('IR:'+c['ticker'],c) for c in companies if c['ticker'] in feeds)
        if not jobs: messagebox.showinfo('Refresh','Enable at least one source in Settings.'); return
        self.alert_start=len(self.store.data['changes'])
        self.running=True; self.cancel.clear(); self.progress_total=len(jobs); self.progress_done=0; self.bar.configure(maximum=len(jobs),value=0); self.refresh_btn.configure(state='disabled'); self.stop_btn.configure(state='normal'); self.watch_btn.configure(state='disabled'); self.discovery_btn.configure(state='disabled'); self.ir_btn.configure(state='disabled'); self.settings_btn.configure(state='disabled'); self.last_auto=dt.datetime.now()
        def worker():
            client=src.Client(s['email']); end=src.today()+dt.timedelta(days=s['days']); mapping=None; mapping_error=None; errors=0
            try:
                for key,c in jobs:
                    if self.cancel.is_set(): break
                    self.q.put(('progress',key))
                    try:
                        if key.startswith('CT:'): result=src.trial_events(client,c,end,self.cancel.is_set)
                        elif key=='FDA': result=src.fda_events(client,companies,end,self.cancel.is_set)
                        elif key.startswith('IR:'): result=research.ir_events(client,c,feeds[c['ticker']],end,self.cancel.is_set)
                        else:
                            if mapping is None and mapping_error is None:
                                try: mapping=src.sec_tickers(client)
                                except Exception as ex: mapping_error=str(ex)
                            if mapping_error: raise RuntimeError(mapping_error)
                            result=src.sec_events(client,c,mapping,end,self.cancel.is_set,s['filings'])
                        self.q.put(('ok',key,result))
                    except InterruptedError: break
                    except Exception as ex: errors+=1; self.q.put(('error',key,str(ex)))
            finally: self.q.put(('done',errors,self.cancel.is_set()))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            while True:
                msg=self.q.get_nowait(); tag=msg[0]
                if tag=='progress': self.status.configure(text='Fetching '+msg[1]+' …')
                elif tag in ('ok','error'):
                    try:
                        if tag=='ok': self.store.replace(msg[1],msg[2])
                        else: self.store.fail(msg[1],msg[2])
                    except Exception as ex: messagebox.showerror('Storage error',str(ex))
                    self.progress_done+=1; self.bar.configure(value=self.progress_done); self.render()
                elif tag=='done':
                    self.running=False; self.refresh_btn.configure(state='normal'); self.stop_btn.configure(state='disabled'); self.watch_btn.configure(state='normal'); self.discovery_btn.configure(state='normal'); self.ir_btn.configure(state='normal'); self.settings_btn.configure(state='normal'); self.status.configure(text=f"{'Stopped' if msg[2] else 'Refresh finished'} · {self.progress_done}/{self.progress_total} source jobs · {msg[1]} failed. See Source health.")
                    watched={c['ticker'] for c in self.store.data['watchlist']}
                    alerts=[x for x in self.store.data['changes'][self.alert_start:] if x['type']=='Date changed' and x['ticker'] in watched]
                    if alerts:
                        lines=[f"{x['ticker']} · {x['title']}\n{x['old']} → {x['new']}\n{x.get('source','')}" for x in alerts[:5]]
                        messagebox.showinfo(f'{len(alerts)} watchlist schedule changes','\n\n'.join(lines)+'\n\nSee Catalyst changes for all records.',parent=self.root)
        except queue.Empty: pass
        self.poll_id=self.root.after(120,self.poll)
    def auto_tick(self):
        if self.store.data['settings']['auto'] and not self.running and dt.datetime.now()-self.last_auto>=dt.timedelta(hours=6): self.refresh()
        self.auto_id=self.root.after(60_000,self.auto_tick)
    def close(self):
        if self.running and not messagebox.askyesno('Refresh running','Stop refresh and exit? Completed source jobs are already saved.'): return
        self.cancel.set(); self.root.after_cancel(self.poll_id); self.root.after_cancel(self.auto_id); self.root.destroy()

if __name__=='__main__':
    root=tk.Tk(); App(root,Store(data_dir())); root.mainloop()
