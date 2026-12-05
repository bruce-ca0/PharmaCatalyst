"""Independent research services; no market-data credentials or order execution."""
import csv
import datetime as dt
import math
import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse
from email.utils import parsedate_to_datetime
import sources as src

BIO = re.compile(r'\b(bio\w*|pharma\w*|therapeutic\w*|life sciences?|medicines?|genomics?|oncology|vaccines?)\b', re.I)

def discover(client):
    payload = client.get('https://www.sec.gov/files/company_tickers_exchange.json', as_json=True)
    if not {'fields','data'} <= payload.keys(): raise ValueError('Unexpected SEC directory format')
    records = []
    for row in payload['data']:
        r = dict(zip(payload['fields'], row))
        name, ticker = str(r.get('name','')), str(r.get('ticker','')).upper()
        if not name or not ticker or not r.get('exchange'): continue
        records.append(dict(ticker=ticker, name=name, exchange=r['exchange'], cik=r.get('cik'), candidate=bool(BIO.search(name))))
    return sorted(records, key=lambda r:(not r['candidate'],r['ticker']))

def company_for(r):
    name = r['name']
    alias = re.sub(r'[, .]+(?:incorporated|inc|corp(?:oration)?|ltd|limited|plc|ag|sa)\.?$', '', name, flags=re.I).strip()
    return dict(ticker=r['ticker'],name=name,aliases=list(dict.fromkeys([name,alias])))

def financials(client,cik):
    url=f'https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json'
    raw=client.get(url,as_json=True); facts=raw.get('facts',{}); us=facts.get('us-gaap',{})
    def candidates(tag,unit,namespace=us):
        return [x for x in namespace.get(tag,{}).get('units',{}).get(unit,[]) if x.get('end') and x.get('filed') and isinstance(x.get('val'),(float,int)) and x['filed']<=src.today().isoformat() and x['end']<=src.today().isoformat()]
    def latest(tag,unit,ns=us):
        return max(candidates(tag,unit,ns),key=lambda x:(x['end'],x['filed']),default=None)
    cash=latest('CashAndCashEquivalentsAtCarryingValue','USD')
    shares=latest('EntityCommonStockSharesOutstanding','shares',facts.get('dei',{}))
    # Annual operating cash flow: do not confuse fiscal YTD with standalone quarters.
    annual=[]
    for x in candidates('NetCashProvidedByUsedInOperatingActivities','USD'):
        try: days=(dt.date.fromisoformat(x['end'])-dt.date.fromisoformat(x['start'])).days+1
        except (KeyError,ValueError): continue
        if 350<=days<=380: annual.append(x)
    flow=max(annual,key=lambda x:(x['end'],x['filed']),default=None)
    runway=None
    if cash and flow and flow['val']<0 and cash['val']>=0:
        runway=cash['val']/(-flow['val']/12)
    return dict(cash=cash,shares=shares,flow=flow,runway=runway,url=url,checked=src.stamp())

def archive_snapshot(data,key,events):
    """Keep last seen and history even when a source drops a row; no outcome inference."""
    history=data.setdefault('history',{}); changes=data.setdefault('changes',[])
    old={e['id']:e for e in data['events'].get(key,[])}; new={e['id']:e for e in events}
    now=src.stamp()
    for e in old.values():
        history.setdefault(e['id'],dict(event=e,first_seen=e['checked'],last_seen=e['checked'],active=True,versions=[]))
    for ident,e in new.items():
        h=history.setdefault(ident,dict(event=e,first_seen=now,last_seen=now,active=True,versions=[]))
        prior=h['event']
        if ident not in old and not h['versions']:
            matches=[v for k,v in old.items() if k not in new and
                     (v['ticker'],v['kind'],v['title'])==(e['ticker'],e['kind'],e['title'])]
            if len(matches)==1: prior=matches[0]
        if (prior['start'],prior['end'])!=(e['start'],e['end']):
            h['versions'].append(dict(event=prior,observed=now))
            signature=[e['ticker'],impact_kind(e['kind']),src.normalize(e['title']),prior['start'],prior['end'],e['start'],e['end']]
            duplicate=any(x.get('signature')==signature and x['time'][:10]==now[:10] for x in reversed(changes))
            if not duplicate:
                changes.append(dict(time=now,ticker=e['ticker'],title=e['title'],old=prior['timing'],new=e['timing'],type='Date changed',id=ident,signature=signature,source=e['url']))
            data['review'].pop(ident,None)
        elif not h['active']:
            changes.append(dict(time=now,ticker=e['ticker'],title=e['title'],old='Not in snapshot',new=e['timing'],type='Reappeared',id=ident))
        h.update(event=e,last_seen=now,active=True)
    for ident,e in old.items():
        if ident not in new:
            history[ident]['active']=False
            changes.append(dict(time=now,ticker=e['ticker'],title=e['title'],old=e['timing'],new='Not in snapshot',type='No longer returned',id=ident))

def record_manual(data,event):
    ident=event['id']; old=data['manual'].get(ident); now=src.stamp()
    h=data['history'].setdefault(ident,dict(event=event,first_seen=now,last_seen=now,active=True,versions=[]))
    if old and (old['start'],old['end'])!=(event['start'],event['end']):
        h['versions'].append(dict(event=old,observed=now)); data['changes'].append(dict(time=now,ticker=event['ticker'],title=event['title'],old=old['timing'],new=event['timing'],type='Manual date edit',id=ident)); data['review'].pop(ident,None)
    h.update(event=event,last_seen=now,active=True); data['manual'][ident]=event

def positive(s):
    v=float(s)
    if not math.isfinite(v) or v<=0: raise ValueError('Expected positive finite number')
    return v

def market_rows(path):
    """USD quote data only. IV in percentage points, straddle premiums per share."""
    result={}
    with open(path,encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if not {'ticker','as_of','source'}<=set(reader.fieldnames or []): raise ValueError('Required: ticker, as_of, source')
        for i,row in enumerate(reader,2):
            try:
                ticker=row['ticker'].strip().upper(); asof=dt.date.fromisoformat(row['as_of']); source=row['source'].strip()
                if not ticker or not source or asof>src.today(): raise ValueError('Invalid ticker, date or source')
                item=dict(as_of=asof.isoformat(),source=source)
                for k in ('price','float_shares','iv_pct','atm_call','atm_put','strike'):
                    val=(row.get(k) or '').strip(); item[k]=positive(val) if val else None
                expiry=(row.get('expiry') or '').strip(); item['expiry']=dt.date.fromisoformat(expiry).isoformat() if expiry else ''
                if any(item[k] is not None for k in ('iv_pct','atm_call','atm_put','strike')) and not expiry: raise ValueError('Option expiry is required for option inputs')
                if expiry and dt.date.fromisoformat(expiry)<asof: raise ValueError('Expiry precedes quote date')
                if ticker in result: raise ValueError('Duplicate ticker')
                result[ticker]=item
            except Exception as ex: raise ValueError(f'Row {i}: {ex}') from ex
    return result

def market_stats(m,f):
    price=m.get('price'); shares=(f.get('shares') or {}).get('val'); expiry=m.get('expiry')
    cap=price*shares if price and shares and shares>0 else None
    move=None; iv_move=None
    if price and expiry:
        asof=dt.date.fromisoformat(m['as_of']); days=(dt.date.fromisoformat(expiry)-asof).days
        strike=m.get('strike')
        if strike and abs(strike-price)/price<=0.05 and m.get('atm_call') and m.get('atm_put'):
            move=100*(m['atm_call']+m['atm_put'])/price
        if m.get('iv_pct') and days>0: iv_move=m['iv_pct']*math.sqrt(days/365)
    return dict(cap=cap,straddle_move=move,iv_move=iv_move)

def historical_rows(path):
    rows=[]
    with open(path,encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if not {'ticker','date','close'}<=set(reader.fieldnames or []): raise ValueError('Required: ticker,date,close')
        for i,r in enumerate(reader,2):
            try:
                d=dt.date.fromisoformat(r['date']); t=r['ticker'].strip().upper(); close=positive(r['close'])
                if not t or d>src.today(): raise ValueError('Invalid ticker or date')
                rows.append((t,d.isoformat(),close))
            except Exception as ex: raise ValueError(f'Row {i}: {ex}') from ex
    return rows

def event_returns(prices,ticker,date,session="unknown"):
    """Close before actual announcement vs first close strictly after, and 5th subsequent close."""
    dates=sorted(prices.get(ticker,{})); before=[x for x in dates if x<date]; after=[x for x in dates if x>date]
    if date in dates and session in ('premarket','intraday'):
        after.insert(0,date)
    elif date in dates and session == 'afterhours':
        before.append(date)
    if not before or not after: return None
    pre=before[-1]; base=prices[ticker][pre]; first=after[0]; fifth=after[4] if len(after)>=5 else None
    # Require reasonably close observations to avoid misleading gaps.
    if (dt.date.fromisoformat(date)-dt.date.fromisoformat(pre)).days>7 or (dt.date.fromisoformat(first)-dt.date.fromisoformat(date)).days>7: return None
    if fifth and (dt.date.fromisoformat(fifth)-dt.date.fromisoformat(date)).days>15: fifth=None
    return dict(pre=pre,first=first,fifth=fifth,r1=100*(prices[ticker][first]/base-1),r5=100*(prices[ticker][fifth]/base-1) if fifth else None)

def ir_events(client,company,url,end,stop):
    if urlparse(url).scheme!='https' or not urlparse(url).hostname: raise ValueError('Enter a public HTTPS RSS/Atom URL')
    raw=client.get(url)
    if '<!DOCTYPE' in raw.upper() or '<!ENTITY' in raw.upper(): raise ValueError('XML document type declarations are not supported')
    root=ET.fromstring(raw); out={}
    entries=root.findall('.//item')+root.findall('.//{*}entry')
    if root.tag.split('}')[-1] not in ('rss','feed','RDF'): raise ValueError('URL did not return an RSS or Atom feed')
    for entry in entries[:50]:
        if stop(): raise InterruptedError()
        def val(*names):
            for name in names:
                el=entry.find(name)
                if el is not None and el.text: return el.text
            return ''
        title=val('title','{*}title'); text=val('description','{*}summary','{*}content'); link=val('link')
        if not link:
            el=entry.find('{*}link'); link=el.get('href','') if el is not None else ''
        link=urljoin(url,link) if link else url
        if urlparse(link).scheme!='https': link=url
        published=val('pubDate','{*}published','{*}updated') or 'Unknown'
        for e in src.extract_candidates(src.plain(title+' '+text),company['ticker'],company['name'],link,published,end):
            e['id']='IR:'+e['id'][4:]; e['source']='Company IR feed'; e['evidence']=e['evidence'].replace('Filing date:', 'Feed publication:').replace('in the filing','in the original announcement'); out[e['id']]=e
    return list(out.values())

def impact_kind(kind):
    return kind.lower().removesuffix(' candidate').removesuffix(' date')

def impact_history(data):
    groups = {}
    for ident, actual in data['actual'].items():
        event = data['history'].get(ident, {}).get('event')
        if not event or event['ticker'] == '—':
            continue
        ticker, day = event['ticker'], actual['date']
        movement = event_returns(data['prices'], ticker, day, actual.get('session','unknown'))
        if movement and math.isfinite(movement['r1']):
            key = (ticker, impact_kind(event['kind']))
            groups.setdefault(key, {})[day] = (movement, event['title'], actual.get('source',''), actual.get('session','unknown'), ident)
    return groups

def price_impact(event, groups):
    from statistics import median
    ticker, kind = event['ticker'], impact_kind(event['kind'])
    if ticker == '—':
        return dict(impact='Unmapped', impact_pct=None, impact_basis='No associated ticker.')
    cutoff = min(event['start'], src.today().isoformat())
    samples = [(day, result, title, url, session) for day,(result,title,url,session,ident) in
               sorted(groups.get((ticker,kind), {}).items())
               if result['first'] < cutoff and ident != event['id']]
    moves = [abs(result['r1']) for _,result,_,_,_ in samples]
    if len(moves) >= 3:
        size = median(moves)
        label = f'{size:.1f}% historical · {len(moves)} dates'
        basis = (f'Median absolute move across {len(moves)} earlier announcement dates for {ticker} '
                 'and this catalyst type. Uses the recorded announcement session to select '
                 'closing prices. Other news may contribute. Direction is unknown.')
    else:
        size = None
        label = 'Insufficient history'
        basis = (f'{len(moves)} of 3 required comparable dates for {ticker}. In Catalyst archive, '
                 'record actual announcements and load closing prices through Company research.')
    for day,result,title,url,session in samples:
        basis += (f"\n{day} ({session}) · {title} · {result['r1']:+.2f}% "
                  f"({result['pre']} to {result['first']}) {url}")
    return dict(impact=label, impact_pct=size, impact_basis=basis)
