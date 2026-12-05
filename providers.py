import asyncio
import datetime as dt
import math

YAHOO = 'Yahoo Finance'
IBKR = 'IBKR'
TRADIER = 'Tradier'


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def install_yahoo():
    import importlib
    import os
    import site
    import subprocess
    import sys
    from pathlib import Path
    interpreter = Path(sys.executable)
    if interpreter.name.lower() == 'pythonw.exe':
        interpreter = interpreter.with_name('python.exe')
    result = subprocess.run([str(interpreter), '-m', 'pip', 'install', 'yfinance'],
                            capture_output=True, text=True, errors='replace', timeout=300,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout)[-900:])
    if site.ENABLE_USER_SITE:
        site.addsitedir(site.getusersitepackages())
    importlib.invalidate_caches()
    import yfinance
    return yfinance.__version__


def yahoo_stock(ticker):
    try:
        import yfinance as yf
    except ImportError as exc:
        raise ValueError('Click Install Yahoo support in this window, then retry.') from exc
    return yf.Ticker(ticker.replace('.', '-'))


def upcoming(end, expiries):
    if end < dt.date.today().isoformat():
        raise ValueError('Select an upcoming catalyst.')
    expiry = min((d for d in expiries if d > end), default=None)
    if not expiry:
        raise ValueError('No listed expiry after this catalyst window.')
    return expiry


def snapshot(ticker, source, expiry, spot, strike, legs):
    for leg in legs.values():
        bid, ask = number(leg['bid']), number(leg['ask'])
        if bid is None or ask is None or not 0 < bid <= ask:
            raise ValueError('The ATM contract lacks a usable bid/ask quote.')
    return dict(ticker=ticker, source=source, expiry=expiry, spot=spot, strike=strike, legs=legs,
                bid=sum(l['bid'] for l in legs.values()), ask=sum(l['ask'] for l in legs.values()),
                stamp='time unavailable · retrieved '+dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'))


def yahoo_quote(ticker, end):
    stock = yahoo_stock(ticker)
    expiry = upcoming(end, stock.options)
    chain = stock.option_chain(expiry)
    spot = number((chain.underlying or {}).get('regularMarketPrice'))
    if not spot or spot <= 0:
        raise ValueError('Underlying price unavailable.')
    books = {}
    for kind, frame in [('call',chain.calls), ('put',chain.puts)]:
        books[kind] = {r.strike:r for r in frame.itertuples() if r.contractSize=='REGULAR' and r.currency=='USD'}
    common = books['call'].keys() & books['put'].keys()
    if not common:
        raise ValueError('No paired standard USD contracts.')
    strike = min(common,key=lambda s:(abs(s-spot),s))
    legs = {}
    for kind, book in books.items():
        row = book[strike]
        legs[kind] = dict(symbol=row.contractSymbol,bid=row.bid,ask=row.ask,iv=number(row.impliedVolatility),
                          volume=number(row.volume),open_interest=number(row.openInterest))
    return snapshot(ticker,YAHOO,expiry,spot,strike,legs)


def ibkr_quote(ticker, end, port):
    # Synchronous ib_async requests run on this worker's own asyncio loop.
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    ib = None
    try:
        from ib_async import IB, Stock, Option
        ib = IB()
        ib.RequestTimeout = 20
        ib.connect('127.0.0.1',port,clientId=83,timeout=8,readonly=True)
        ib.reqMarketDataType(3)
        stock = Stock(ticker,'SMART','USD')
        if not ib.qualifyContracts(stock):
            raise ValueError('No unique USD stock contract.')
        spot = number(ib.reqTickers(stock)[0].marketPrice())
        if not spot or spot <= 0:
            raise ValueError('No IBKR stock price. Check market-data permissions.')
        chains = ib.reqSecDefOptParams(stock.symbol,'','STK',stock.conId)
        chain = next((c for c in chains if c.exchange=='SMART' and c.tradingClass==stock.symbol and c.multiplier=='100'),None)
        if not chain:
            raise ValueError('No standard SMART option chain.')
        expiry = upcoming(end,[dt.datetime.strptime(d,'%Y%m%d').date().isoformat() for d in chain.expirations])
        template = Option(ticker,expiry.replace('-',''),exchange='SMART',currency='USD',tradingClass=chain.tradingClass,multiplier='100')
        pairs = {}
        for detail in ib.reqContractDetails(template):
            c = detail.contract
            pairs.setdefault(c.strike,{})[c.right] = c
        valid = [s for s,pair in pairs.items() if 'C' in pair and 'P' in pair]
        if not valid:
            raise ValueError('No paired calls and puts for this expiry.')
        strike = min(valid,key=lambda s:(abs(s-spot),s))
        quotes = ib.reqTickers(pairs[strike]['C'],pairs[strike]['P'])
        legs = {('call' if q.contract.right=='C' else 'put'):dict(symbol=q.contract.localSymbol,bid=q.bid,ask=q.ask) for q in quotes}
        if set(legs)!={'call','put'}: raise ValueError('Incomplete IBKR snapshot.')
        return snapshot(ticker,'IBKR · live or delayed',expiry,spot,strike,legs)
    except ImportError as exc:
        raise ValueError('Install the IBKR provider with: py -m pip install ib_async') from exc
    finally:
        if ib is not None: ib.disconnect()
        loop.close()
        asyncio.set_event_loop(None)
