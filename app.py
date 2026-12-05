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

def straddle_expiry_pnl(quote, underlying_price):
    premium=(quote['bid']+quote['ask'])/2
    return abs(underlying_price-quote['strike'])-premium

def option_move_for_event(event, quote, today):
    unavailable=dict(option_move='—',option_move_pct=None,option_basis='No saved option quote.')
    if event['ticker']=='—':
        unavailable['option_basis']='No associated ticker.'
        return unavailable
    if not quote or quote.get('ticker')!=event['ticker']:
        return unavailable
    expiry=quote.get('expiry','')
    if event['end']<today:
        unavailable['option_basis']='Catalyst window has passed.'
        return unavailable
    if expiry<max(today,event['end']):
        unavailable['option_basis']=f'Saved quote expiry {expiry or "unknown"} does not cover the catalyst window.'
        return unavailable
    spot=providers.number(quote.get('spot'))
    bid=providers.number(quote.get('bid'))
    ask=providers.number(quote.get('ask'))
    if spot is None or spot<=0 or bid is None or ask is None or bid<0 or ask<bid:
        unavailable['option_basis']='Saved quote has no usable underlying price and combined bid/ask.'
        return unavailable
    move=50*(bid+ask)/spot
    return dict(option_move=f'{move:.1f}% to expiry',option_move_pct=move,
                option_basis=f"{quote.get('source','Manual')} straddle midpoint / spot; expires {expiry}; quoted {quote.get('stamp','time unavailable')}.")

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
        self.root=root; self.store=store; self.q=queue.Queue(); self.option_q=queue.Queue(); self.option_quotes_running=False; self.option_poll_id=None; self.option_start_id=None; self.option_quote_total=0; self.option_quote_completed=0; self.option_quote_failures=[]; self.cancel=threading.Event(); self.running=False; self.visible=[]; self.index={}; self.sort_col='start'; self.reverse=False; self.progress_total=0; self.progress_done=0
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
        self.build(); self.render(); self.poll_id=self.root.after(120,self.poll); self.auto_id=self.root.after(60_000,self.auto_tick); self.last_auto=dt.datetime.now(); self.option_start_id=self.root.after(700,self.load_option_quotes); root.protocol('WM_DELETE_WINDOW',self.close)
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
        self.option_refresh_btn=ttk.Button(toolbar,text='Refresh option moves',command=self.load_option_quotes); self.option_refresh_btn.pack(side='left',padx=3)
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
        self.columns=('timing','ticker','kind','phase','confidence','impact','option_move','title','company','source'); self.tree=ttk.Treeview(table,columns=self.columns,show='headings',selectmode='browse'); self.tree.grid(row=0,column=0,sticky='nsew'); table.rowconfigure(0,weight=1); table.columnconfigure(0,weight=1)
        for col,label,width in zip(self.columns,['Date / window','Ticker','Catalyst','Phase','Evidence / status','Historical impact','Option-implied move','Event / asset','Company','Source'],[215,66,185,75,210,175,180,300,180,130]):
            self.tree.heading(col,text=label,command=lambda c=col:self.sort(c)); self.tree.column(col,width=width,minwidth=45,stretch=col=='title')
        sy=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview); sy.grid(row=0,column=1,sticky='ns'); sx=ttk.Scrollbar(table,orient='horizontal',command=self.tree.xview); sx.grid(row=1,column=0,sticky='ew'); self.tree.configure(yscrollcommand=sy.set,xscrollcommand=sx.set,displaycolumns=self.columns[:8]); self.tree.tag_configure('odd',background='#f4f7fb'); self.tree.bind('<<TreeviewSelect>>',lambda _:self.details()); self.tree.bind('<Double-1>',lambda _:self.open_source())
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
            option_move=option_move_for_event(e,quote,today)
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
            events.append(dict(e, **impact, **option_move, schedule=schedule, option=self.quote_summary(e)))
        if new_snapshots: self.store.save()
        events.sort(key=lambda e:((e['impact_pct'] if e['impact_pct'] is not None else -1) if self.sort_col=='impact' else (e['option_move_pct'] if e['option_move_pct'] is not None else -1) if self.sort_col=='option_move' else str(e.get(self.sort_col,'')).lower(),e['ticker'],e['title']),reverse=self.reverse); self.visible=events; self.index={}
        self.tree.delete(*self.tree.get_children())
        for i,e in enumerate(events):
            key=str(i); self.index[key]=e; state=review.get(e['id'],''); values=[e[x] for x in self.columns]; values[0]=e['timing']+' · '+e['schedule']; values[4]=state+' | '+e['confidence'] if state else e['confidence']; self.tree.insert('','end',iid=key,values=values,tags=('odd',) if i%2 else ())
            if prior and prior['id']==e['id']: self.tree.selection_set(key)
        for label,value in zip(self.metric_labels,[len(events),len(self.store.data['watchlist']),sum('PDUFA' in e['kind'] or 'advisory' in e['kind'] or 'NDA/BLA' in e['kind'] for e in events),max(0,len(self.store.data['changes'])-self.store.data['seen_changes'])]): label.configure(text=str(value))
        self.change_btn.configure(text=f"Catalyst changes ({max(0,len(self.store.data['changes'])-self.store.data['seen_changes'])})")
        self.details()
    def details(self):
        e=self.selected(); self.detail.configure(state='normal'); self.detail.delete('1.0','end'); self.detail_title.configure(text=(e['ticker']+'  |  '+e['kind']) if e else 'Select an event to inspect the source')
        if e: self.detail.insert('1.0',f"{e['title']}\n{e['company']}  •  {e['timing']}  •  {e['confidence']}\nSchedule: {e['schedule']} {self.store.data['confirmed'].get(e['id'],{}).get('url','') if e['schedule']=='Company-confirmed' else ''}\nOptions: {e['option']}\nHistorical price impact: {e['impact']}  •  {e['impact_basis']}\nOption-implied move: {e['option_move']}  •  {e['option_basis']}\nDate bounds: {e['start']} to {e['end']}  |  Retrieved: {e['checked']}\nSource: {e['url']}\n\n{e['evidence']}")
        elif not self.visible: self.detail.insert('1.0','No events match the current filters. Refresh public sources, broaden filters, enable unmapped FDA notices, or add a catalyst manually. No sample events are presented as live data.')
        self.detail.configure(state='disabled')

    def lookup_option_quote(self,ticker,end,provider,port,token='',sandbox=True):
        if provider=='Yahoo Finance': return providers.yahoo_quote(ticker,end)
        if provider=='IBKR': return providers.ibkr_quote(ticker,end,port)
        if provider=='Tradier': return option_data.lookup(ticker,end,token,sandbox)
        raise ValueError('Unsupported option quote provider: '+provider)

    def load_option_quotes(self):
        if self.option_start_id:
            self.root.after_cancel(self.option_start_id)
        self.option_start_id=None
        if self.option_quotes_running: return
        if self.running:
            self.status.configure(text='Refresh option moves after the source refresh finishes.')
            return
        today=src.today()
        horizon=(today+dt.timedelta(days=int(self.window.get()))).isoformat()
        eligible={}
        manual_quotes=0
        for event in self.store.all_events():
            if (event['ticker']=='—' or event['end']<today.isoformat() or event['start']>horizon):
                continue
            existing=self.store.data['straddles'].get(event['id'])
            if existing and str(existing.get('source','Manual')).lower().startswith('manual'):
                manual_quotes+=1
                continue
            eligible.setdefault((event['ticker'],event['end']),{})[event['id']]=existing
        if not eligible:
            message=('No upcoming mapped catalysts in the cached calendar; refresh sources first.'
                     if not manual_quotes else 'No online option quotes to refresh; manual quotes are preserved.')
            self.status.configure(text=message)
            return

        provider=self.store.data['settings']['provider']
        token=''
        sandbox=True
        if provider=='Yahoo Finance':
            from importlib.util import find_spec
            if find_spec('yfinance') is None:
                self.status.configure(text='Option refresh unavailable: Yahoo support is not installed. Install it in an Option quote window or choose another provider in Settings.')
                return
        elif provider=='Tradier':
            token=os.getenv('TRADIER_SANDBOX_TOKEN','').strip()
            if not token:
                token=os.getenv('TRADIER_TOKEN','').strip()
                sandbox=False
            if not token:
                self.status.configure(text='Option refresh unavailable: set TRADIER_SANDBOX_TOKEN or TRADIER_TOKEN, or choose another provider in Settings.')
                return
        port=self.store.data['settings']['ib_port']
        targets=list(eligible.items())
        self.option_quotes_running=True
        self.option_quote_total=len(targets)
        self.option_quote_completed=0
        self.option_quote_skipped=0
        self.option_quote_failures=[]
        self.option_refresh_btn.configure(state='disabled')
        self.status.configure(text=f'Retrieving option quotes in background: 0/{len(targets)} catalyst dates.')

        def worker():
            for (ticker,end),previous_quotes in targets:
                try:
                    quote=self.lookup_option_quote(ticker,end,provider,port,token,sandbox)
                except Exception as exc:
                    self.option_q.put(('error',ticker,str(exc)))
                else:
                    self.option_q.put(('quote',ticker,end,previous_quotes,quote))
            self.option_q.put(('done',))

        threading.Thread(target=worker,daemon=True).start()
        self.option_poll_id=self.root.after(150,self.poll_option_quotes)

    def poll_option_quotes(self):
        changed=False
        finished=False
        schedules={event['id']:(event['ticker'],event['end']) for event in self.store.all_events()}
        saved_quotes=self.store.data['straddles']
        while True:
            try: result=self.option_q.get_nowait()
            except queue.Empty: break
            if result[0]=='quote':
                _,ticker,end,previous_quotes,quote=result
                updated=False
                for ident,previous in previous_quotes.items():
                    if schedules.get(ident)==(ticker,end) and saved_quotes.get(ident) is previous:
                        saved_quotes[ident]=quote
                        updated=True
                changed=changed or updated
                if not updated:
                    self.option_quote_skipped+=1
                self.option_quote_completed+=1
            elif result[0]=='error':
                _,ticker,error=result
                self.option_quote_failures.append((ticker,error))
                self.option_quote_completed+=1
            elif result[0]=='done':
                finished=True
        save_error=''
        if changed:
            try: self.store.save()
            except Exception as exc: save_error=str(exc)
            self.render()
        if finished:
            self.option_quotes_running=False
            self.option_refresh_btn.configure(state='normal')
            successes=self.option_quote_completed-len(self.option_quote_failures)-self.option_quote_skipped
            message=f'Option refresh finished: {successes}/{self.option_quote_total} catalyst dates updated.'
            if self.option_quote_skipped:
                message+=f' {self.option_quote_skipped} skipped after a catalyst or quote changed.'
            if self.option_quote_failures:
                ticker,error=self.option_quote_failures[0]
                message+=f' {len(self.option_quote_failures)} failed; first error for {ticker}: {error}'
            if save_error:
                message+=' Quotes could not be saved: '+save_error
            self.status.configure(text=message)
            self.option_poll_id=None
            return
        self.status.configure(text=f'Retrieving option quotes in background: {self.option_quote_completed}/{self.option_quote_total} catalyst dates.')
        self.option_poll_id=self.root.after(150,self.poll_option_quotes)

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
        w,p=self.research_window('Option quote · '+e['ticker'],'900x720')
        w.minsize(780,620)
        ttk.Label(p,text='ATM straddle snapshot · first expiry strictly after '+e['end'],
                  foreground='#536b83').pack(anchor='w',pady=(0,12))
        provider=self.store.data['settings']['provider']
        source_card=tk.Frame(p,bg='white',highlightbackground='#d6e0ec',highlightthickness=1,padx=14,pady=10)
        source_card.pack(fill='x',pady=(0,10))
        tk.Label(source_card,text='QUOTE SOURCE',bg='white',fg='#667d91',
                 font=('Segoe UI',9,'bold')).pack(anchor='w')
        tk.Label(source_card,text=provider+'  ·  change provider in Settings',bg='white',fg='#172b42',
                 font=('Segoe UI',11,'bold')).pack(anchor='w',pady=(2,0))
        auth=ttk.Frame(source_card)
        if provider=='Tradier': auth.pack(anchor='w',fill='x',pady=(8,0))
        env=tk.StringVar(value=getattr(self,'quote_env','Sandbox'))
        if provider=='Tradier':
            ttk.Label(auth,text='Environment').grid(row=0,column=0,sticky='w',padx=(0,8))
            ttk.Combobox(auth,textvariable=env,values=('Sandbox','Production'),state='readonly',width=14).grid(row=0,column=1,sticky='w')
            ttk.Label(auth,text='API token (kept in memory for this session)').grid(row=1,column=0,columnspan=2,sticky='w',pady=(6,0))
        credentials=getattr(self,'quote_tokens',{})
        token=tk.StringVar()
        def select_token(*_):
            key='TRADIER_SANDBOX_TOKEN' if env.get()=='Sandbox' else 'TRADIER_TOKEN'
            token.set(credentials.get(env.get(),os.getenv(key,'')))
        env.trace_add('write',select_token)
        select_token()
        if provider=='Tradier':
            ttk.Entry(auth,textvariable=token,show='*',width=42).grid(row=1,column=2,sticky='ew',padx=(8,0),pady=(6,0))
            auth.columnconfigure(2,weight=1)
        status=tk.StringVar()
        if provider=='Yahoo Finance': self.yahoo_setup(source_card,w,status)
        actions=ttk.Frame(p)
        actions.pack(fill='x',pady=(0,8))
        button=ttk.Button(actions,text='Fetch / refresh quote',style='Accent.TButton')
        button.pack(side='left')
        ttk.Button(actions,text='Enter manually',command=lambda:(w.destroy(),self.manual_option(e))).pack(side='right')
        ttk.Label(p,textvariable=status,wraplength=820).pack(anchor='w',pady=(0,8))

        metrics=ttk.Frame(p)
        metrics.pack(fill='x',pady=(0,10))
        metric_values={name:tk.StringVar(value='—') for name in ('Underlying','ATM strike','Expiry','Straddle mid')}
        for column,(name,value) in enumerate(metric_values.items()):
            metrics.columnconfigure(column,weight=1,uniform='quote-metric')
            card=tk.Frame(metrics,bg='white',highlightbackground='#d6e0ec',highlightthickness=1,padx=12,pady=10)
            card.grid(row=0,column=column,sticky='ew',padx=(0 if column==0 else 5,0 if column==3 else 5))
            tk.Label(card,text=name.upper(),bg='white',fg='#667d91',
                     font=('Segoe UI',8,'bold')).pack(anchor='w')
            tk.Label(card,textvariable=value,bg='white',fg='#172b42',
                     font=('Segoe UI',13,'bold')).pack(anchor='w',pady=(3,0))

        preview=tk.StringVar()
        details=tk.Label(p,textvariable=preview,bg='#edf2f7',fg='#536b83',
                        font=('Segoe UI',9),wraplength=820,justify='left')
        details.pack(fill='x',anchor='w',pady=(0,8))
        chart_card=tk.Frame(p,bg='white',highlightbackground='#d6e0ec',highlightthickness=1,padx=12,pady=10)
        chart_card.pack(fill='both',expand=True)
        chart_head=tk.Frame(chart_card,bg='white')
        chart_head.pack(fill='x',pady=(0,6))
        tk.Label(chart_head,text='EXPIRATION PAYOFF',bg='white',fg='#172b42',
                 font=('Segoe UI',10,'bold')).pack(side='left')
        tk.Label(chart_head,text='Long ATM straddle · $ / share',bg='white',fg='#667d91',
                 font=('Segoe UI',9)).pack(side='right')
        chart=tk.Canvas(chart_card,bg='white',height=230,highlightthickness=0)
        chart.pack(fill='both',expand=True)
        chart_quote=[None]
        def draw_chart(_event=None):
            chart.delete('all')
            width,height=chart.winfo_width(),chart.winfo_height()
            if width<240 or height<140: return
            q=chart_quote[0]
            if not q:
                chart.create_text(width/2,height/2,text='Fetch a quote to see the estimated expiry payoff.',
                                  fill='#71859a',font=('Segoe UI',10))
                return
            spot,strike=q['spot'],q['strike']
            premium=(q['bid']+q['ask'])/2
            x_min=max(0,min(spot*.82,strike-premium*1.25))
            x_max=max(spot*1.18,strike+premium*1.25)
            if x_max<=x_min: return
            left,right,top,bottom=62,width-18,18,height-42
            plot_w,plot_h=right-left,bottom-top
            def pnl(price): return straddle_expiry_pnl(q,price)
            values=[pnl(x_min+(x_max-x_min)*i/100) for i in range(101)]
            y_min=min(values+[0,-premium])*1.12
            y_max=max(values+[0])*1.12
            if y_max-y_min<0.01: y_max,y_min=1,-1
            def px(price): return left+(price-x_min)/(x_max-x_min)*plot_w
            def py(value): return bottom-(value-y_min)/(y_max-y_min)*plot_h
            for i in range(5):
                y=y_min+(y_max-y_min)*i/4
                y_pos=py(y)
                chart.create_line(left,y_pos,right,y_pos,fill='#e8edf2')
                chart.create_text(left-8,y_pos,text=f'{y:,.0f}',anchor='e',fill='#71859a',font=('Segoe UI',8))
            for i in range(5):
                price=x_min+(x_max-x_min)*i/4
                x_pos=px(price)
                chart.create_line(x_pos,top,x_pos,bottom,fill='#f0f3f6')
                chart.create_text(x_pos,bottom+14,text=f'${price:,.0f}',anchor='n',fill='#71859a',font=('Segoe UI',8))
            zero=py(0)
            chart.create_line(left,zero,right,zero,fill='#8292a3',dash=(4,3))
            for breakeven in (strike-premium,strike+premium):
                if x_min<=breakeven<=x_max:
                    x_pos=px(breakeven)
                    chart.create_line(x_pos,top,x_pos,bottom,fill='#aab7c4',dash=(2,3))
                    chart.create_text(x_pos,top+2,text=f'BE ${breakeven:,.2f}',anchor='n',
                                      fill='#71859a',font=('Segoe UI',7))
            for i in range(100):
                x1=x_min+(x_max-x_min)*i/100
                x2=x_min+(x_max-x_min)*(i+1)/100
                y1,y2=pnl(x1),pnl(x2)
                color='#087d80' if (y1+y2)/2>=0 else '#c45d5d'
                chart.create_line(px(x1),py(y1),px(x2),py(y2),fill=color,width=3)
            chart.create_oval(px(strike)-4,py(-premium)-4,px(strike)+4,py(-premium)+4,
                              fill='#c45d5d',outline='white',width=1)
            chart.create_text((left+right)/2,height-4,text='Underlying price at expiry',
                              anchor='s',fill='#536b83',font=('Segoe UI',8))
        chart.bind('<Configure>',draw_chart)
        quote_note=tk.StringVar(value='Illustrative expiry value only; excludes fees and does not predict catalyst-day returns.')
        ttk.Label(p,textvariable=quote_note,foreground='#71859a').pack(anchor='w',pady=(6,8))

        def update_quote():
            q=self.store.data['straddles'].get(e['id'])
            if q and q.get('ticker')==e['ticker']:
                metric_values['Underlying'].set(f"${q['spot']:,.2f}")
                metric_values['ATM strike'].set(f"${q['strike']:,.2f}")
                metric_values['Expiry'].set(q['expiry'])
                metric_values['Straddle mid'].set(f"${(q['bid']+q['ask'])/2:,.2f}")
                preview.set(self.quote_summary(e))
                chart_quote[0]=q
            else:
                for value in metric_values.values(): value.set('—')
                preview.set('No saved quote yet. Fetch a quote or enter one manually.')
                chart_quote[0]=None
            draw_chart()
        update_quote()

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
                update_quote()
            def lookup():
                return self.lookup_option_quote(e['ticker'],e['end'],provider,
                                                self.store.data['settings']['ib_port'],secret,mode=='Sandbox')
            self.research_job(w,button,status,lookup,done)
        button.configure(command=fetch)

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
        cols=['ticker','company','kind','title','phase','timing','start','end','confidence','review','source','url','evidence','checked','impact','impact_pct','impact_basis','option_move','option_move_pct','option_basis','schedule','option']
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
        self.cancel.set(); self.root.after_cancel(self.poll_id); self.root.after_cancel(self.auto_id)
        if self.option_start_id: self.root.after_cancel(self.option_start_id)
        if self.option_poll_id: self.root.after_cancel(self.option_poll_id)
        self.root.destroy()

if __name__=='__main__':
    root=tk.Tk(); App(root,Store(data_dir())); root.mainloop()
