"""Research workspaces for BioCatalyst; all network work runs off the Tk thread."""
import datetime as dt
import csv, queue, threading, webbrowser
import providers
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
import research as r
import sources as src


def forecast_label(data,ident,actual):
    f=data['forecasts'].get(ident)
    if not f or (actual and f['asof']>=actual['date']): return '—'
    return f"{f['impact']} ({f['asof']})"

def fmt(value, suffix=''):
    return '—' if value is None else f'{value:,.2f}{suffix}'

def millions(v): return '—' if v is None else f'${v/1e6:,.1f}M'

class ResearchUI:
    def research_window(self, title, size='1050x690'):
        w=self.modal(title,size); w.minsize(680,450)
        p=ttk.Frame(w,padding=20); p.pack(fill='both',expand=True)
        ttk.Label(p,text=title,style='Section.TLabel').pack(anchor='w',pady=(0,12))
        return w,p

    def research_job(self,w,button,status,task,done):
        if self.running or getattr(self,'research_busy',False):
            messagebox.showinfo('Busy','Finish the active refresh first.',parent=w); return
        self.research_busy=True; button.configure(state='disabled'); status.set('Retrieving source data…')
        q=queue.Queue()
        def worker():
            try: q.put((True,task()))
            except Exception as e: q.put((False,str(e)))
        threading.Thread(target=worker,daemon=True).start()
        def poll():
            try: ok,value=q.get_nowait()
            except queue.Empty: self.root.after(150,poll); return
            self.research_busy=False
            if not w.winfo_exists(): return
            button.configure(state='normal')
            if ok:
                try: done(value); status.set('Updated successfully.')
                except Exception as e: status.set('Could not save: '+str(e))
            else: status.set('Request failed: '+value)
        self.root.after(150,poll)

    def yahoo_setup(self,parent,w,status):
        import importlib.util
        if importlib.util.find_spec('yfinance') is not None: return
        button=ttk.Button(parent,text='Install Yahoo support')
        button.configure(command=lambda:self.research_job(w,button,status,providers.install_yahoo,
                         lambda version:button.pack_forget()))
        button.pack(anchor='w',pady=4)
        status.set('Yahoo support is missing from the Python installation running BioCatalyst.')

    def sec_contact(self,w):
        settings=self.store.data['settings']
        while True:
            email=settings.get('email','').strip()
            if '@' in email and not any(c.isspace() for c in email): return email
            email=simpledialog.askstring('SEC data access','Contact email for SEC requests (saved on this computer):',parent=w)
            if email is None: return None
            email=email.strip()
            if '@' in email and not any(c.isspace() for c in email):
                settings['email']=email
                self.store.save()
                return email
            messagebox.showerror('SEC contact','Enter a valid contact email.',parent=w)

    def discovery(self):
        w,p=self.research_window('Company discovery')
        ttk.Label(p,text='Search the SEC exchange directory. Name-based biotech screening is a starting point, not an industry classification.').pack(anchor='w')
        bar=ttk.Frame(p); bar.pack(fill='x',pady=12)
        search=tk.StringVar(); screen=tk.BooleanVar(value=True); status=tk.StringVar(value='Load the directory using your SEC contact email in Settings.')
        ttk.Entry(bar,textvariable=search,width=32).pack(side='left',padx=(0,8)); ttk.Checkbutton(bar,text='Biopharma name candidates only',variable=screen).pack(side='left')
        load=ttk.Button(bar,text='Load SEC directory',style='Accent.TButton'); load.pack(side='right')
        tree=self.research_table(p,('ticker','name','exchange','candidate','watch'),('Ticker','Company','Exchange','Name match','Watchlist'),(100,430,120,105,100),'extended')
        records={}
        def render(*_):
            tree.delete(*tree.get_children()); records.clear(); words=search.get().lower().split(); watch={c['ticker'] for c in self.store.data['watchlist']}
            for x in self.store.data['directory']:
                if screen.get() and not x['candidate']: continue
                if not all(t in (x['ticker']+' '+x['name']+' '+str(x['exchange'])).lower() for t in words): continue
                ident=str(len(records)); records[ident]=x
                tree.insert('','end',iid=ident,values=(x['ticker'],x['name'],x['exchange'],'Yes' if x['candidate'] else '—','Added' if x['ticker'] in watch else ''),tags=('odd',) if len(records)%2 else ())
            count.configure(text=f'{len(records):,} matches • {len(watch)} companies watched')
        def loaded(data): self.store.data['directory']=data; self.store.save(); render()
        def fetch():
            email=self.sec_contact(w)
            if not email: return
            self.research_job(w,load,status,lambda:r.discover(src.Client(email)),loaded)
        load.configure(command=fetch)
        footer=ttk.Frame(p); footer.pack(fill='x',pady=8); count=ttk.Label(footer); count.pack(side='left')
        def add():
            if self.running: return
            watch={c['ticker'] for c in self.store.data['watchlist']}; n=0
            for i in tree.selection():
                x=records[i]
                if x['ticker'] not in watch: self.store.data['watchlist'].append(r.company_for(x)); watch.add(x['ticker']); n+=1
            self.store.save(); render(); self.render(); status.set(f'Added {n} companies. Verify sponsor aliases before refreshing.')
        ttk.Button(footer,text='Add selected to watchlist',style='Accent.TButton',command=add).pack(side='right')
        ttk.Label(p,textvariable=status,wraplength=950).pack(anchor='w'); search.trace_add('write',render); screen.trace_add('write',render); render()

    def research_table(self,p,cols,labels,widths,select='browse'):
        f=ttk.Frame(p); f.pack(fill='both',expand=True); f.rowconfigure(0,weight=1); f.columnconfigure(0,weight=1)
        t=ttk.Treeview(f,columns=cols,show='headings',selectmode=select); t.grid(row=0,column=0,sticky='nsew')
        for c,l,width in zip(cols,labels,widths): t.heading(c,text=l); t.column(c,width=width,minwidth=60,stretch=c in ('name','title'))
        sb=ttk.Scrollbar(f,command=t.yview); sb.grid(row=0,column=1,sticky='ns'); sx=ttk.Scrollbar(f,orient='horizontal',command=t.xview); sx.grid(row=1,column=0,sticky='ew'); t.configure(yscrollcommand=sb.set,xscrollcommand=sx.set); t.tag_configure('odd',background='#f0f5fa'); return t

    def company_research(self):
        w,p=self.research_window('Company research','940x720')
        choices=sorted({c['ticker'] for c in self.store.data['watchlist']}|set(self.store.data['market'])|set(self.store.data['financials']))
        selected=self.selected(); ticker=tk.StringVar(value=selected['ticker'] if selected and selected['ticker'] in choices else choices[0] if choices else '')
        bar=ttk.Frame(p); bar.pack(fill='x',pady=(0,12)); ttk.Label(bar,text='Ticker').pack(side='left'); ttk.Combobox(bar,textvariable=ticker,values=choices,width=15).pack(side='left',padx=8)
        load=ttk.Button(bar,text='Fetch SEC financials',style='Accent.TButton'); load.pack(side='left',padx=5)
        status=tk.StringVar(value='Select a ticker and fetch prices or SEC financials.')
        body=ttk.Frame(p); body.pack(fill='both',expand=True); text=tk.Text(body,wrap='word',font=('Segoe UI',11),relief='flat',bg='white',fg='#172b42',padx=18,pady=16); scroll=ttk.Scrollbar(body,command=text.yview); scroll.pack(side='right',fill='y'); text.pack(side='left',fill='both',expand=True); text.configure(yscrollcommand=scroll.set)
        def render(*_):
            t=ticker.get().strip().upper(); f=self.store.data['financials'].get(t,{}); m=self.store.data['market'].get(t,{}); stats=r.market_stats(m,f)
            cash=f.get('cash') or {}; flow=f.get('flow') or {}; shares=f.get('shares') or {}
            lines=[f'{t}  /  FINANCIAL PROFILE','',f"Cash and equivalents: {millions(cash.get('val'))}  |  as of {cash.get('end','—')}",f"Annual operating cash flow: {millions(flow.get('val'))}  |  {flow.get('start','—')} to {flow.get('end','—')}",f"Illustrative cash runway: {fmt(f.get('runway'),' months')}",f"Common shares outstanding: {fmt(shares.get('val'))}  |  as of {shares.get('end','—')}",f"SEC retrieved: {f.get('checked','—')}",f"Source: {f.get('url','Not retrieved')}",'','MARKET SNAPSHOT',f"USD share price: {fmt(m.get('price'))}",f"Approx. market cap (price × reported shares): {millions(stats['cap'])}",f"Imported public float (shares): {fmt(m.get('float_shares'))}",f"Annualized implied volatility: {fmt(m.get('iv_pct'),'%')}",f"Option expiry / strike: {m.get('expiry') or '—'} / {fmt(m.get('strike'))}",f"ATM call / put premium: {fmt(m.get('atm_call'))} / {fmt(m.get('atm_put'))}",f"Straddle cost / underlying: {fmt(stats['straddle_move'],'%')}",f"IV × sqrt(days/365): {fmt(stats['iv_move'],'%')}",f"Quote date / source: {m.get('as_of','—')} / {m.get('source','—')}",'','NOTES','Cash runway is a rough cash-only estimate using the latest reported annual operating burn; it excludes marketable securities, financing, debt, capex and future changes. Missing or positive operating flow yields no estimate. Market cap uses potentially stale SEC shares, may be wrong for ADRs or multiple share classes. Option inputs are user-supplied; implied moves are approximations for the option expiry, not catalyst-specific forecasts.']
            yahoo=self.store.data.get('yahoo_profiles',{}).get(t)
            if not f: lines[:9]=[t+' / COMPANY RESEARCH','Fetch SEC financials to load cash, cash flow and shares outstanding.','']
            if not m:
                start=lines.index('MARKET SNAPSHOT')
                del lines[start:lines.index('NOTES')]
            if yahoo:
                lines[1:1]=['Yahoo share price: '+fmt(yahoo['price'])+' '+str(yahoo['currency']),
                            'Yahoo market cap: '+fmt(yahoo['market_cap'])+' '+str(yahoo['currency']),
                            'Retrieved: '+yahoo['asof']]
            for ident,q in self.store.data['straddles'].items():
                if q.get('ticker')==t:
                    lines.append(f"Option expiry {q['expiry']} · strike {q['strike']:g} · "
                                 f"{50*(q['bid']+q['ask'])/q['spot']:.1f}% expiry-level move · {q.get('source','Manual')} · {q['stamp']}")
            text.configure(state='normal'); text.delete('1.0','end'); text.insert('1.0','\n'.join(lines)); text.configure(state='disabled')
        def fetch():
            t=ticker.get().strip().upper(); email=self.sec_contact(w)
            if not email: return
            def task():
                client=src.Client(email); mapping=src.sec_tickers(client)
                if t not in mapping: raise ValueError('Ticker not found in SEC mapping')
                return r.financials(client,mapping[t]['cik_str'])
            def done(data): self.store.data['financials'][t]=data; self.store.save(); render()
            self.research_job(w,load,status,task,done)
        load.configure(command=fetch)
        yahoo_button=ttk.Button(bar,text='Fetch Yahoo price & history')
        yahoo_button.pack(side='left',padx=4)
        def fetch_yahoo():
            symbol=ticker.get().strip().upper()
            def task():
                stock=providers.yahoo_stock(symbol)
                history=stock.history(period='1y',auto_adjust=False)
                closes={d.date().isoformat():float(v) for d,v in history['Close'].dropna().items() if v>0}
                if not closes: raise ValueError('No closing prices returned.')
                info=stock.fast_info
                profile=dict(price=next(reversed(closes.values())),currency='',market_cap=None,asof=src.stamp())
                for field,attr in [('price','last_price'),('currency','currency'),('market_cap','market_cap')]:
                    try:
                        value=getattr(info,attr)
                        if value is not None: profile[field]=value if field=='currency' else providers.number(value) or profile[field]
                    except Exception:
                        continue
                return profile,closes
            def done(result):
                profile,closes=result
                self.store.data['yahoo_profiles'][symbol]=profile
                stored=self.store.data['prices'].setdefault(symbol,{})
                for day,value in closes.items():
                    if day<src.today().isoformat(): stored.setdefault(day,value)
                self.store.save()
                render()
                self.render()
            self.research_job(w,yahoo_button,status,task,done)
        yahoo_button.configure(command=fetch_yahoo)
        self.yahoo_setup(p,w,status)
        def import_market():
            path=filedialog.askopenfilename(parent=w,filetypes=[('CSV','*.csv')]);
            if not path: return
            try:
                new=r.market_rows(path); self.store.data['market'].update(new); self.store.save(); render(); status.set(f'Imported {len(new)} market snapshots.')
            except Exception as e: messagebox.showerror('Import failed',str(e),parent=w)
        ttk.Button(bar,text='Import market CSV',command=import_market).pack(side='left',padx=5)
        ttk.Label(p,textvariable=status,wraplength=850).pack(anchor='w',pady=8); ticker.trace_add('write',render); render()

    def changes_window(self):
        w,p=self.research_window('Catalyst changes')
        ttk.Label(p,text='Changes observed after successful refreshes. Disappearance is not confirmation of cancellation or completion.').pack(anchor='w',pady=(0,10))
        t=self.research_table(p,('time','ticker','type','old','new','title','source'),('Observed','Ticker','Change','Previous date','New date','Event','Source'),(160,65,125,105,105,240,200))
        for i,x in enumerate(reversed(self.store.data['changes'])): t.insert('','end',values=(x['time'],x['ticker'],x['type'],x['old'],x['new'],x['title'],x.get('source','—')),tags=('odd',) if i%2 else ())
        def seen(): self.store.data['seen_changes']=len(self.store.data['changes']); self.store.save(); self.render(); w.destroy()
        ttk.Button(p,text='Mark all changes seen',command=seen,style='Accent.TButton').pack(anchor='e',pady=10)
        if not self.store.data['changes']: ttk.Label(p,text='No changes recorded yet. Subsequent successful refreshes establish comparisons.').pack(anchor='w')

    def history_window(self):
        w,p=self.research_window('Catalyst archive & event study','1150x750')
        ttk.Label(p,text='Archived schedules are not actual results dates. Record an actual announcement date and source to calculate historical returns.').pack(anchor='w',pady=(0,8))
        bar=ttk.Frame(p); bar.pack(fill='x',pady=(0,8)); status=tk.StringVar(); search=tk.StringVar(); ttk.Entry(bar,textvariable=search,width=30).pack(side='left')
        tree=self.research_table(p,('ticker','timing','state','actual','forecast','r1','r5','title'),('Ticker','Last schedule','Snapshot','Actual date','Pre-event estimate','Reaction close','5th close','Event'),(75,130,110,115,190,105,105,450))
        records={}
        def render(*_):
            tree.delete(*tree.get_children()); records.clear(); data=self.store.data; query=search.get().lower().strip()
            for ident,h in sorted(data['history'].items(),key=lambda x:x[1]['event']['start'],reverse=True):
                e=h['event']; a=data['actual'].get(ident,{})
                if query not in (e['ticker']+' '+e['title']+' '+e['kind']).lower(): continue
                ret=r.event_returns(data['prices'],e['ticker'],a['date'],a.get('session','unknown')) if a else None; i=str(len(records)); records[i]=ident
                tree.insert('','end',iid=i,values=(e['ticker'],e['timing'],'Last returned' if h['active'] else 'Archived',a.get('date','—'),forecast_label(self.store.data,ident,a),fmt(ret.get('r1'),'%') if ret else '—',fmt(ret.get('r5'),'%') if ret else '—',e['title']),tags=('odd',) if len(records)%2 else ())
            status.set(f'{len(records)} archived events • daily close windows follow the recorded session; unknown timing spans the date (not causal or executable returns).')
        def import_prices():
            path=filedialog.askopenfilename(parent=w,filetypes=[('CSV','*.csv')]);
            if not path: return
            try:
                rows=r.historical_rows(path)
                for t,d,v in rows: self.store.data['prices'].setdefault(t,{})[d]=v
                self.store.save(); render(); self.render()
            except Exception as e: messagebox.showerror('Import failed',str(e),parent=w)
        def record():
            selection=tree.selection()
            if not selection: return
            ident=records[selection[0]]; old=self.store.data['actual'].get(ident,{})
            date=simpledialog.askstring('Actual announcement date','Exact date (YYYY-MM-DD), not scheduled date:',initialvalue=old.get('date',''),parent=w)
            if not date: return
            try:
                if dt.date.fromisoformat(date)>src.today(): raise ValueError('Actual date cannot be in the future')
            except ValueError as ex: messagebox.showerror('Invalid date',str(ex),parent=w); return
            url=simpledialog.askstring('Actual source','Primary announcement URL:',initialvalue=old.get('source',''),parent=w)
            if not url or not url.startswith(('https://','http://')): return
            session=simpledialog.askstring('Announcement session','Exchange-local session: premarket, intraday, afterhours or unknown',initialvalue=old.get('session','unknown'),parent=w)
            if session is None: return
            session=session.strip().lower()
            if session not in ('premarket','intraday','afterhours','unknown'): return messagebox.showerror('Invalid session','Choose one of the four session names.',parent=w)
            self.store.data['actual'][ident]={'date':date,'source':url,'session':session}; self.store.save(); render(); self.render()
        def export_archive():
            path=filedialog.asksaveasfilename(parent=w,defaultextension='.csv',initialfile='catalyst_history.csv');
            if not path: return
            try:
                with open(path,'w',encoding='utf-8-sig',newline='') as f:
                    writer=csv.writer(f); writer.writerow(['ticker','event','schedule','first_seen','last_seen','active','actual_date','actual_source','pre_close_date','next_close_date','next_close_return_pct','fifth_close_date','fifth_close_return_pct','source','session','pre_event_estimate'])
                    for ident,h in self.store.data['history'].items():
                        e=h['event']; a=self.store.data['actual'].get(ident,{}); ret=(r.event_returns(self.store.data['prices'],e['ticker'],a['date'],a.get('session','unknown')) or {}) if a else {}
                        row=[e['ticker'],e['title'],e['timing'],h['first_seen'],h['last_seen'],h['active'],a.get('date'),a.get('source'),ret.get('pre'),ret.get('first'),ret.get('r1'),ret.get('fifth'),ret.get('r5'),e['url'],a.get('session','unknown'),forecast_label(self.store.data,ident,a)]; writer.writerow(["'"+x if isinstance(x,str) and x.startswith(('=','+','-','@','\t','\r')) else x for x in row])
                status.set('Archive exported.')
            except Exception as e: messagebox.showerror('Export failed',str(e),parent=w)
        def view():
            selection=tree.selection()
            if not selection: return
            ident=records[selection[0]]; h=self.store.data['history'][ident]; e=h['event']; a=self.store.data['actual'].get(ident,{})
            messagebox.showinfo('Archived evidence',e['title']+'\n'+e['url']+'\n\n'+e['evidence'][:2000]+'\n\nPrior schedules: '+', '.join(v['event']['timing'] for v in h['versions'])+'\nActual source: '+a.get('source','Not recorded'),parent=w)
        for label,cmd in [('Import prices CSV',import_prices),('Record actual date',record),('Inspect evidence',view),('Export archive',export_archive)]: ttk.Button(bar,text=label,command=cmd).pack(side='left',padx=4)
        ttk.Label(p,textvariable=status,wraplength=1000).pack(anchor='w',pady=8); search.trace_add('write',render); render()

    def ir_feeds(self):
        w,p=self.research_window('Investor relations feeds','820x560')
        ttk.Label(p,text='One public HTTPS RSS or Atom URL per line: TICKER|https://…\nUse an official company investor relations feed. Feed summaries may omit key details; candidates require review.').pack(anchor='w',pady=(0,10))
        text=tk.Text(p,font=('Consolas',11),wrap='word',relief='flat',padx=12,pady=12); text.pack(fill='both',expand=True); text.insert('1.0','\n'.join(t+'|'+u for t,u in self.store.data['ir_feeds'].items()))
        def save():
            try:
                from urllib.parse import urlparse
                feeds={}; watch={c['ticker'] for c in self.store.data['watchlist']}
                for i,line in enumerate(text.get('1.0','end').splitlines(),1):
                    if not line.strip() or line.lstrip().startswith('#'): continue
                    t,u=map(str.strip,line.split('|',1)); t=t.upper(); parsed=urlparse(u)
                    if t not in watch or parsed.scheme!='https' or not parsed.hostname: raise ValueError(f'Line {i}: use a watched ticker and HTTPS feed URL')
                    feeds[t]=u
                self.store.data['ir_feeds']=feeds; self.store.save(); w.destroy()
            except Exception as e: messagebox.showerror('Invalid feed list',str(e),parent=w)
        ttk.Button(p,text='Save feeds',style='Accent.TButton',command=save).pack(anchor='e',pady=10)
