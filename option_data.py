"""Read-only Tradier market data for a catalyst."""
import datetime as dt
import json
import math
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def lookup(ticker, end, token, sandbox):
    host = 'sandbox.tradier.com' if sandbox else 'api.tradier.com'

    def get(path, **params):
        request = Request('https://' + host + '/v1/markets/' + path + '?' + urlencode(params),
                          headers={'Accept': 'application/json', 'Authorization': 'Bearer ' + token})
        try:
            with urlopen(request, timeout=15) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise ValueError('Check the token, selected environment and market-data access.') from exc
            raise ValueError(f'Tradier returned HTTP {exc.code}. Try again later.') from exc

    quote = (get('quotes', symbols=ticker).get('quotes') or {}).get('quote') or {}
    if quote.get('symbol') != ticker:
        raise ValueError('No underlying quote for ' + ticker)
    spot = float(quote.get('last') or 0)
    if not math.isfinite(spot) or spot <= 0:
        raise ValueError('No usable underlying price.')
    expiries = (get('options/expirations', symbol=ticker).get('expirations') or {}).get('date') or []
    if isinstance(expiries, str):
        expiries = [expiries]
    today = dt.date.today().isoformat()
    if end < today:
        raise ValueError('Select an upcoming catalyst for a current option quote.')
    expiry = min((d for d in expiries if d > end), default=None)
    if not expiry:
        raise ValueError('No listed expiry after the catalyst window.')
    rows = (get('options/chains', symbol=ticker, expiration=expiry).get('options') or {}).get('option') or []
    pairs = {}
    for row in ([rows] if isinstance(rows, dict) else rows):
        if (row.get('root_symbol') != ticker or row.get('contract_size') != 100 or
                row.get('option_type') not in ('call','put')):
            continue
        strike = float(row['strike'])
        pairs.setdefault(strike, {})[row['option_type']] = row
    strikes = [s for s, legs in pairs.items() if len(legs) == 2 and s > 0 and math.isfinite(s)]
    if not strikes:
        raise ValueError('No standard same-strike call and put for this expiry.')
    strike = min(strikes, key=lambda s: (abs(s-spot), s))
    legs = {}
    timestamps = []
    for kind, row in pairs[strike].items():
        bid, ask = row.get('bid'), row.get('ask')
        if bid is None or ask is None or not (0 < bid <= ask < math.inf):
            raise ValueError('The nearest strike lacks a usable two-sided ' + kind + ' quote.')
        legs[kind] = dict(bid=bid, ask=ask, symbol=row['symbol'])
        timestamps.extend([row.get('bid_date'), row.get('ask_date')])
    stamp = 'timestamp unavailable'
    if all(isinstance(t,(float,int)) and t > 0 for t in timestamps):
        stamp = dt.datetime.fromtimestamp(min(timestamps)/1000,dt.timezone.utc).isoformat()
    return dict(ticker=ticker, expiry=expiry, spot=spot, strike=strike, stamp=stamp, legs=legs,
                bid=sum(v['bid'] for v in legs.values()), ask=sum(v['ask'] for v in legs.values()),
                source='Tradier sandbox (delayed)' if sandbox else 'Tradier production')
