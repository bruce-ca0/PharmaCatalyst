"""Public-source adapters. No third-party packages or API keys required."""
import calendar, datetime as dt, html, json, re, time, urllib.request, urllib.parse
from html.parser import HTMLParser

CT = 'https://clinicaltrials.gov/api/v2/studies'
FDA = 'https://www.fda.gov/advisory-committees/advisory-committee-calendar'
FDA_CALENDAR_JSON = 'https://www.fda.gov/datatables-json/advisory-committee-calendar-json'
SEC = 'https://www.sec.gov'
MONTH = r'January|February|March|April|May|June|July|August|September|October|November|December|Jan\.?|Feb\.?|Mar\.?|Apr\.?|Jun\.?|Jul\.?|Aug\.?|Sep\.?|Sept\.?|Oct\.?|Nov\.?|Dec\.?'
DATE_RE = re.compile(r'\b(?:'+MONTH+r')\s+\d{1,2}(?:st|nd|rd|th)?,?\s+20\d{2}\b', re.I)
WINDOW_RE = re.compile(r'\b(?:Q[1-4]\s+20\d{2}|(?:first|second|third|fourth) quarter(?: of)?\s+20\d{2}|(?:first|second) half(?: of)?\s+20\d{2}|(?:H1|H2)\s+20\d{2})\b', re.I)

def today(): return dt.date.today()
def stamp(): return dt.datetime.now().astimezone().isoformat(timespec='seconds')

def interval(value):
    """Return inclusive date bounds; never turn a month or quarter into a point date."""
    value = value.strip()
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        d=dt.date.fromisoformat(value); return d,d
    if re.fullmatch(r'\d{4}-\d{2}',value):
        y,m=map(int,value.split('-')); return dt.date(y,m,1),dt.date(y,m,calendar.monthrange(y,m)[1])
    if re.fullmatch(r'\d{4}',value):
        y=int(value); return dt.date(y,1,1),dt.date(y,12,31)
    s=value.lower().replace('.',''); y=int(re.search(r'20\d{2}',s).group()) if re.search(r'20\d{2}',s) else 0
    q=re.search(r'\bq([1-4])\b',s)
    if not q and 'quarter' in s:
        qn=next((i for i,w in enumerate(['first','second','third','fourth'],1) if w in s),None)
    else: qn=int(q.group(1)) if q else None
    if qn and y:
        m=qn*3; return dt.date(y,m-2,1),dt.date(y,m,calendar.monthrange(y,m)[1])
    if y and ('half' in s or re.search(r'\bh[12]\b',s)):
        h=1 if 'first' in s or 'h1' in s else 2; return dt.date(y,1 if h==1 else 7,1),dt.date(y,6 if h==1 else 12,30 if h==1 else 31)
    s=re.sub(r'(\d)(st|nd|rd|th)\b',r'\1',s).replace(',','').replace('sept ','sep ')
    for fmt in ('%B %d %Y','%b %d %Y','%m/%d/%Y'):
        try:
            d=dt.datetime.strptime(s,fmt).date(); return d,d
        except ValueError: pass
    raise ValueError('Unrecognized date: '+value)

def event(ticker, company, kind, title, phase, timing, confidence, source, url, evidence, key):
    start,end=interval(timing)
    return dict(id=key,ticker=ticker,company=company,kind=kind,title=title,phase=phase,timing=timing,start=start.isoformat(),end=end.isoformat(),confidence=confidence,source=source,url=url,evidence=evidence,checked=stamp())

class Client:
    def __init__(self,email=''):
        self.email=email; self.sec_last=0
    def get(self,url,params=None,as_json=False):
        if params: url+='?'+urllib.parse.urlencode(params)
        host=urllib.parse.urlparse(url).hostname or ''
        sec=host=='sec.gov' or host.endswith('.sec.gov')
        if sec:
            if not self.email or '@' not in self.email: raise ValueError('Set an SEC contact email first.')
            time.sleep(max(0,0.35-(time.monotonic()-self.sec_last))); self.sec_last=time.monotonic()
        headers={'User-Agent':('BioCatalyst research '+self.email if sec else 'BioCatalyst/1.0 (public research desktop client)'), 'Accept':'application/json' if as_json else 'text/html, */*'}
        attempts=4
        for attempt in range(attempts):
            try:
                with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=18) as response:
                    raw=response.read(25_000_001)
                    if len(raw)>25_000_000: raise ValueError('Response exceeds 25 MB safety limit')
                    result=raw.decode('utf-8',errors='replace')
                    return json.loads(result) if as_json else result
            except urllib.error.HTTPError as e:
                if attempt<attempts-1 and e.code in (429,500,502,503,504):
                    time.sleep(min(30,3*(2**attempt))); continue
                raise
            except json.JSONDecodeError as e:
                if attempt<attempts-1:
                    time.sleep(attempt+1); continue
                raise ValueError(f'Invalid JSON response from {host} at {url} after {attempts} attempts.') from e
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if attempt<attempts-1:
                    time.sleep(attempt+1); continue
                raise

def normalize(s): return ' '.join(re.findall(r'[a-z0-9]+',s.lower()))
def matches(text,aliases):
    text=' '+normalize(text)+' '
    return any(' '+normalize(a)+' ' in text for a in aliases if len(normalize(a))>=3)

def trial_events(client,company,end,stop):
    out={}; ticker=company['ticker']; name=company['name']; aliases=company['aliases'] or [name]
    query=' OR '.join('"'+a.replace('"','')+'"' for a in aliases)
    params={'format':'json','pageSize':100,'query.spons':query,'filter.advanced':f'AREA[StudyType]INTERVENTIONAL AND AREA[PrimaryCompletionDate]RANGE[{today().isoformat()}, {end.isoformat()}]','filter.overallStatus':'RECRUITING,ACTIVE_NOT_RECRUITING,NOT_YET_RECRUITING,ENROLLING_BY_INVITATION','fields':'NCTId,BriefTitle,OverallStatus,PrimaryCompletionDate,LeadSponsorName,Phase,Condition,InterventionName,LastUpdatePostDate'}
    while True:
        if stop(): raise InterruptedError()
        data=client.get(CT,params,True)
        for study in data.get('studies',[]):
            p=study.get('protocolSection',{}); i=p.get('identificationModule',{}); s=p.get('statusModule',{}); d=p.get('designModule',{}); sponsor=p.get('sponsorCollaboratorsModule',{}).get('leadSponsor',{}).get('name','')
            if not matches(sponsor,aliases): continue
            phases=d.get('phases',[])
            if not any(x in ('EARLY_PHASE1','PHASE1','PHASE2','PHASE3','PHASE4') for x in phases): continue
            date=s.get('primaryCompletionDateStruct',{}); nct=i.get('nctId'); timing=date.get('date','')
            if not nct or not timing: continue
            try: a,b=interval(timing)
            except ValueError: continue
            if b<today() or a>end: continue
            phase='/'.join(x.replace('EARLY_PHASE1','Early Phase 1').replace('PHASE','Phase ') for x in phases)
            drugs=', '.join(x.get('name','') for x in p.get('armsInterventionsModule',{}).get('interventions',[]) if x.get('name'))
            evidence=f"Lead sponsor: {sponsor}\nPrimary completion: {timing} ({date.get('type','unspecified')})\nStatus: {s.get('overallStatus','')}\nRegistry updated: {s.get('lastUpdatePostDateStruct',{}).get('date','unknown')}\nInterventions: {drugs or 'not supplied'}\nThis is the primary endpoint data-collection milestone, not a predicted readout."
            key=f'CT:{ticker}:{nct}'
            out[key]=event(ticker,name,'Trial primary completion',i.get('briefTitle',nct),phase,timing,'Registry estimate' if date.get('type')!='ACTUAL' else 'Registry actual','ClinicalTrials.gov',f'https://clinicaltrials.gov/study/{nct}',evidence,key)
        token=data.get('nextPageToken')
        if not token: break
        params['pageToken']=token
    return list(out.values())

class Plain(HTMLParser):
    def __init__(self): super().__init__(convert_charrefs=True); self.parts=[]; self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style','ix:hidden'): self.skip+=1
        if tag in ('p','div','tr','li','br','h1','h2','h3','td'): self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style','ix:hidden') and self.skip: self.skip-=1
        if tag in ('p','div','tr','li','td'): self.parts.append('\n')
    def handle_data(self,data):
        if not self.skip: self.parts.append(data)
    def plain(self): return re.sub(r'\s+',' ',' '.join(self.parts)).strip()
def plain(s):
    p=Plain(); p.feed(s); return p.plain()

class FDAMeetingTitle(Plain):
    def __init__(self):
        super().__init__()
        self.href = ''

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag == 'a' and not self.href:
            self.href = dict(attrs).get('href') or ''

def fda_events(client,companies,end,stop):
    rows = client.get(FDA_CALENDAR_JSON, as_json=True)
    if not isinstance(rows, list):
        raise ValueError('Expected the FDA calendar to return a list of meetings.')
    fields = ('field_start_date', 'field_end_date', 'title', 'field_contributing_office', 'field_center')
    out = []
    has_dated_meetings = False
    start = today()
    for row in rows:
        if stop(): raise InterruptedError()
        if not isinstance(row, dict) or not all(isinstance(row.get(key), str) for key in fields):
            raise ValueError('The FDA calendar returned missing or invalid meeting fields.')
        start_text = row['field_start_date'].strip()
        if not start_text:
            continue
        date = dt.datetime.strptime(start_text.split()[0], '%m/%d/%Y').date()
        has_dated_meetings = True
        if not start <= date <= end:
            continue
        meeting = FDAMeetingTitle()
        meeting.feed(row['title'])
        meeting.close()
        title = meeting.plain()
        if not title:
            raise ValueError('The FDA calendar returned a meeting without a title.')
        desc = ' '.join(title if key == 'title' else row[key] for key in fields)
        if not re.search(r'drug|biologic|vaccine|pharmac|oncolog|therap|blood|cellular|CDER|CBER',desc,re.I): continue
        url = urllib.parse.urljoin(FDA, meeting.href)
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != 'https' or parsed.hostname not in ('www.fda.gov', 'fda.gov'):
            url = FDA
        note=''
        if url!=FDA:
            try: note=plain(client.get(url))
            except Exception as e: note='Meeting detail unavailable: '+str(e)
        # FDA listing confirms the meeting; sponsor associations require checking.
        related=[c for c in companies if matches(title+' '+note,c['aliases']+[c['name']])]
        for c in related or [{'ticker':'—','name':'Sponsor not mapped'}]:
            key=f'FDA:{c["ticker"]}:{url}:{date.isoformat()}:{title}'
            out.append(event(c['ticker'],c['name'],'FDA advisory committee',title,'',date.isoformat(),'Official schedule' if c['ticker']=='—' else 'Official date / verify sponsor','FDA',url,desc+'\n'+(note[:16000] if note else '')+'\nSponsor mapping is a text match, not verified attribution.',key))
    if rows and not has_dated_meetings:
        raise ValueError('The FDA calendar returned meeting rows without any dates.')
    return out

# Conservative extraction: require an explicit prospective term close to a date;
# all SEC candidates remain review-required, not automatically confirmed dates.
PDUFA=re.compile(r'\b(?:PDUFA|Prescription Drug User Fee Act|target action date|FDA action date|goal date)\b',re.I)
FORWARD=re.compile(r'\b(?:expect\w*|anticipat\w*|schedul\w*|target\w*|plan\w*|aim\w*|set|assigned|established|upcoming|due|goal|will|on track|by)\b',re.I)
READOUT=re.compile(r'\b(?:top[- ]?line|read[- ]?out|data readout|clinical (?:trial )?(?:data|results)|trial results|results from (?:the|our)|report(?:ing)? (?:the )?(?:data|results))\b',re.I)
SUBMIT=re.compile(r'\b(?:NDA|BLA|sNDA|sBLA|new drug application|biologics license application)\b',re.I)
CONFERENCE=re.compile(r'\b(?:present\w*|abstract\w*|poster\w*|oral presentation)\b',re.I)
MEETING=re.compile(r'\b(?:conference|congress|annual meeting|symposium|ASCO|AACR|ESMO|ASH|AAN|EHA)\b',re.I)

def extract_candidates(text,ticker,company,url,filing_date,end):
    out={}
    for m in list(DATE_RE.finditer(text))+list(WINDOW_RE.finditer(text)):
        timing=m.group();
        try: a,b=interval(timing)
        except ValueError: continue
        if b<today() or a>end: continue
        # Keep a local clause, avoid borrowing language from another nearby paragraph.
        lo=max(0,m.start()-240); hi=min(len(text),m.end()+170)
        before=text[lo:m.start()]; after=text[m.end():hi]
        # sentence boundaries (avoid decimal values and common abbreviations)
        cuts=list(re.finditer(r'[;!?]|(?<!\bU\.S)(?<!\bInc)(?<!\bLtd)\.\s+(?=[A-Z])',before))
        if cuts: before=before[cuts[-1].end():]
        cut=re.search(r'[;!?]|(?<!\bU\.S)(?<!\bInc)(?<!\bLtd)\.\s+(?=[A-Z])',after)
        if cut: after=after[:cut.start()+1]
        context=(before+timing+after).strip()
        if re.search(r'\b(?:cancelled|canceled|withdrawn|no longer|previously scheduled|originally scheduled)\b',context,re.I): continue
        if PDUFA.search(context) and FORWARD.search(context): kind='PDUFA candidate'
        elif READOUT.search(context) and FORWARD.search(context): kind='Trial readout candidate'
        elif SUBMIT.search(context) and re.search(r'\b(?:submit\w*|filing|file|submission)\b',context,re.I) and FORWARD.search(context): kind='NDA/BLA submission candidate'
        elif CONFERENCE.search(context) and MEETING.search(context) and FORWARD.search(context): kind='Conference presentation candidate'
        else: continue
        phase_match=re.search(r'\bphase\s*([1234]|IV|I{1,3})\b',context,re.I)
        phase='Phase '+{'I':'1','II':'2','III':'3','IV':'4'}.get(phase_match.group(1).upper(),phase_match.group(1)) if phase_match else ''
        # Deduplicate identical excerpts within document, not separate drugs sharing a date.
        import hashlib
        key='SEC:'+ticker+':'+hashlib.sha256((kind+'|'+a.isoformat()+'|'+normalize(context)).encode()).hexdigest()[:24]
        out[key]=event(ticker,company,kind,context[:190],phase,timing,'Disclosure candidate / review','SEC EDGAR',url,f'Filing date: {filing_date}\nExtracted passage: {context}\nAutomated extraction; verify event, drug, and date in the filing. May be superseded.',key)
    return list(out.values())

def sec_tickers(client):
    data=client.get(SEC+'/files/company_tickers.json',as_json=True)
    return {v['ticker'].upper():v for v in data.values() if isinstance(v,dict) and 'ticker' in v}

def sec_events(client,company,mapping,end,stop,max_filings=8):
    ticker=company['ticker']; record=mapping.get(ticker)
    if not record: raise ValueError('Ticker not found in current SEC mapping; check listing/rename')
    cik=int(record['cik_str']); root=f'{SEC}/Archives/edgar/data/{cik}'
    data=client.get(f'https://data.sec.gov/submissions/CIK{cik:010d}.json',as_json=True)
    rec=data.get('filings',{}).get('recent',{}); out={}; errors=[]; count=0; cutoff=today()-dt.timedelta(days=240)
    for form,fd,acc,doc in zip(rec.get('form',[]),rec.get('filingDate',[]),rec.get('accessionNumber',[]),rec.get('primaryDocument',[])):
        if stop(): raise InterruptedError()
        if fd<cutoff.isoformat(): break
        if form not in ('8-K','6-K','10-Q','10-K','20-F','40-F'): continue
        if count>=max_filings: break
        count+=1; folder=f'{root}/{acc.replace("-","")}'
        # Full filing includes the exhibits; avoid parsing large SGML/binary attachments.
        url=f'{folder}/{acc}.txt'
        try:
            raw=client.get(url); chunks=re.findall(r'<DOCUMENT>(.*?)</DOCUMENT>',raw,re.I|re.S)
            docs=[]
            for chunk in chunks:
                typ=re.search(r'<TYPE>\s*([^\r\n<]+)',chunk,re.I); filename=re.search(r'<FILENAME>\s*([^\r\n<]+)',chunk,re.I)
                if not typ or not filename: continue
                if typ.group(1).strip().upper() not in (form,'EX-99','EX-99.1','EX-99.2','EX-99.3','EX-99.01','EX-99.02'): continue
                body=re.search(r'<TEXT>(.*?)(?:</TEXT>|$)',chunk,re.I|re.S)
                if body: docs.append((body.group(1),folder+'/'+urllib.parse.quote(filename.group(1).strip())))
            if not docs: docs=[(client.get(folder+'/'+urllib.parse.quote(doc)),folder+'/'+urllib.parse.quote(doc))]
            for content,link in docs:
                for e in extract_candidates(plain(content),ticker,company['name'],link,fd,end):
                    out.setdefault(e['id'],e)
        except Exception as e: errors.append(f'{fd}: {e}')
    if errors: raise RuntimeError(f'{len(errors)} of {count} filings failed; keeping previous cache. First error: {errors[0]}')
    return list(out.values())
