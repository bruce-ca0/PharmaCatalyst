"""Build a provenance-preserving historical catalyst dataset."""
import argparse
import csv
import datetime as dt
import json
import math
import os
import re
import statistics
import sys
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
from bisect import bisect_left
from html.parser import HTMLParser
from pathlib import Path

import providers
import research
import sources

PRICE_LOOKBACK = dt.timedelta(days=45)
CT_FIELDS = ','.join((
    'NCTId', 'BriefTitle', 'ResultsFirstPostDate', 'LeadSponsorName',
    'Phase', 'StudyType', 'PrimaryCompletionDate', 'Condition',
    'InterventionName',
))
CSV_FIELDS = [
    'ticker', 'company', 'event_date', 'event_date_basis', 'event_type',
    'event_title', 'phase', 'source', 'source_id', 'source_url', 'evidence',
    'review_required', 'review_status', 'review_note',
    'price_return_1_session_pct', 'price_return_5_sessions_pct',
    'price_return_20_sessions_pct', 'price_volatility_20_sessions_annualized_pct',
    'label_first_close_pct',
    'label_first_close_date', 'label_fifth_close_pct', 'label_fifth_close_date',
    'price_data_source', 'price_data_note',
]
for _window in (30, 90):
    CSV_FIELDS.extend((
        f'insider_{_window}d_purchase_shares',
        f'insider_{_window}d_sale_shares',
        f'insider_{_window}d_net_shares',
        f'insider_{_window}d_purchase_value_usd',
        f'insider_{_window}d_sale_value_usd',
        f'insider_{_window}d_purchase_transactions',
        f'insider_{_window}d_sale_transactions',
        f'insider_{_window}d_unique_insiders',
    ))


def local_data_path():
    if os.getenv('BIOCATALYST_HOME'):
        return Path(os.environ['BIOCATALYST_HOME']) / 'data.json'
    if os.name == 'nt':
        return Path(os.getenv('LOCALAPPDATA', str(Path.home()))) / 'BioCatalyst' / 'data.json'
    return Path.home() / '.biocatalyst' / 'data.json'


CHECKPOINT_VERSION = 2


def checkpoint_identity(companies, start, end):
    return {
        'version': CHECKPOINT_VERSION,
        'start': start.isoformat(),
        'end': end.isoformat(),
        'watchlist': [
            {
                'ticker': company['ticker'].upper(),
                'name': company['name'],
                'aliases': list(company.get('aliases', [])),
            }
            for company in companies
        ],
    }


def checkpoint_path_for_output(output):
    target = Path(output)
    return target.with_name(target.name + '.checkpoint.json')


def save_checkpoint(path, checkpoint):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + '.tmp')
    try:
        with temp.open('w', encoding='utf-8') as f:
            json.dump(checkpoint, f, ensure_ascii=False)
        temp.replace(target)
    except Exception:
        if temp.exists():
            temp.unlink()
        raise


def load_checkpoint(path, identity):
    target = Path(path)
    if target.exists():
        with target.open(encoding='utf-8') as f:
            checkpoint = json.load(f)
        if checkpoint.get('identity', {}).get('version') != identity['version']:
            raise ValueError(
                f'Unsupported dataset checkpoint version in {target}. '
                'Choose another output filename to start a fresh collection.'
            )
        if checkpoint.get('identity') != identity:
            raise ValueError(
                f'Existing checkpoint {target} belongs to a different watchlist or date range. '
                'Choose another output filename or remove that checkpoint before starting over.'
            )
        return checkpoint
    return {
        'identity': identity,
        'source_complete': False,
        'completed_companies': [],
        'events': [],
        'company_filings': {},
        'insider_data': {},
        'completed_form4': {},
        'completed_insider_tickers': [],
    }


def load_local_data(path=None):
    target = Path(path) if path else local_data_path()
    if not target.is_file():
        raise FileNotFoundError(f'BioCatalyst data file not found: {target}')
    with target.open(encoding='utf-8') as f:
        data = json.load(f)
    if not isinstance(data.get('watchlist'), list) or not data['watchlist']:
        raise ValueError('The local BioCatalyst watchlist is empty.')
    return data


def date_text(value):
    value = str(value).strip()
    try:
        if re.fullmatch(r'[0-9]{8}', value):
            return dt.datetime.strptime(value, '%Y%m%d').date().isoformat()
        return dt.date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return ''


def _progress(callback, message):
    if callback:
        callback(message)


def _submission_history_rows(payload):
    # SEC issuer indexes wrap recent filings. Archived indexes list the same columns at the root.
    columns = payload.get('filings', {}).get('recent', payload)
    required = ('accessionNumber', 'form', 'filingDate')
    if not isinstance(columns, dict) or not all(isinstance(columns.get(key), list) for key in required):
        raise ValueError('The SEC filing index is missing required columns.')
    if len({len(columns[key]) for key in required}) != 1:
        raise ValueError('The SEC filing index has inconsistent column lengths.')
    records = {}
    documents = columns.get('primaryDocument', [])
    items = columns.get('items', [])
    for index, accession in enumerate(columns['accessionNumber']):
        records[accession] = dict(
            form=columns['form'][index],
            filing_date=columns['filingDate'][index],
            accession=accession,
            document=documents[index] if index < len(documents) else '',
            items=items[index] if index < len(items) else '',
        )
    return records


def all_sec_submissions(client, cik, start, end, progress=None, label=''):
    """Read recent and historical filing indexes, only requesting overlapping files."""
    url = f'https://data.sec.gov/submissions/CIK{int(cik):010d}.json'
    payload = client.get(url, as_json=True)
    records = _submission_history_rows(payload)
    history_files = []
    for entry in payload.get('filings', {}).get('files', []):
        filing_from, filing_to = entry.get('filingFrom', ''), entry.get('filingTo', '')
        if filing_to and filing_to < start.isoformat():
            continue
        if filing_from and filing_from > end.isoformat():
            continue
        name = entry.get('name')
        if not name:
            continue
        history_files.append(name)
    for index, name in enumerate(history_files, 1):
        if index == 1 or index % 5 == 0 or index == len(history_files):
            _progress(progress, f'{label} SEC filing indexes: {index}/{len(history_files)}')
        history = client.get('https://data.sec.gov/submissions/' + name, as_json=True)
        records.update(_submission_history_rows(history))
    return [
        row for row in records.values()
        if start.isoformat() <= row['filing_date'] <= end.isoformat()
        and row['form'] in ('8-K', '4')
    ]


def _archive_url(cik, accession, document):
    accession_path = accession.replace('-', '')
    path = urllib.parse.quote(document, safe='/')
    return f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession_path}/{path}'


def form4_xml_from_submission(raw, accession):
    for document in re.findall(r'<DOCUMENT>(.*?)</DOCUMENT>', raw, re.I | re.S):
        form = re.search(r'<TYPE>\s*([^\r\n<]+)', document, re.I)
        if not form or form.group(1).strip().upper() not in ('4', '4/A'):
            continue
        xml = re.search(r'<XML>\s*(.*?)\s*</XML>', document, re.I | re.S)
        if xml:
            return xml.group(1).strip()
        text = re.search(r'<TEXT>(.*?)(?:</TEXT>|$)', document, re.I | re.S)
        if text:
            return text.group(1).strip()
    raise ValueError(f'Raw SEC submission {accession} contains no Form 4 document.')


def sec_event_rows(company, cik, filings, start, end):
    rows = []
    for filing in filings:
        if filing['form'] != '8-K':
            continue
        day = date_text(filing['filing_date'])
        if not day or not start.isoformat() <= day <= end.isoformat():
            continue
        items = ','.join(part.strip() for part in (filing.get('items') or '').split(',') if part.strip())
        labels = []
        for code, label in (
            ('1.01', 'Material agreement'), ('2.02', 'Results disclosure'),
            ('7.01', 'Regulation FD disclosure'), ('8.01', 'Other event'),
        ):
            if code in items.split(','):
                labels.append(label)
        event_type = ' / '.join(labels) + ' (8-K)' if labels else 'SEC 8-K filing'
        accession = filing['accession']
        url = _archive_url(cik, accession, filing.get('document', ''))
        rows.append(dict(
            ticker=company['ticker'], company=company['name'], event_date=day,
            event_date_basis='SEC filing date', event_type=event_type,
            event_title=f'{company["name"]} Form 8-K' + (f' · items {items}' if items else ''),
            phase='', source='SEC EDGAR Form 8-K',
            source_id=f'SEC:{company["ticker"]}:{accession}', source_url=url,
            evidence=f'Filed {day}; reported items: {items or "not supplied"}. '
                     'A filing date is not necessarily the first market announcement. '
                     'Review the filing and identify any catalyst before analysis.',
            review_required='true', review_status='unreviewed',
            review_note='Automated filing candidate; verify catalyst, event date and market timing.',
        ))
    return rows


def clinical_trials_events(client, company, start, end, progress=None):
    aliases = company.get('aliases') or [company['name']]
    query = ' OR '.join('"' + alias.replace('"', '') + '"' for alias in aliases if alias)
    if not query:
        return []
    params = {
        'format': 'json', 'pageSize': 100, 'query.spons': query,
        'filter.advanced': (
            f'AREA[ResultsFirstPostDate]RANGE[{start.isoformat()}, {end.isoformat()}]'
        ),
        'fields': CT_FIELDS,
    }
    out = {}
    page_number = 0
    while True:
        data = client.get(sources.CT, params, as_json=True)
        page_number += 1
        _progress(
            progress,
            f'{company["ticker"]} ClinicalTrials.gov: page {page_number}, '
            f'{len(data.get("studies", []))} studies',
        )
        for study in data.get('studies', []):
            protocol = study.get('protocolSection', {})
            ident = protocol.get('identificationModule', {})
            status = protocol.get('statusModule', {})
            sponsor = protocol.get('sponsorCollaboratorsModule', {}).get('leadSponsor', {}).get('name', '')
            if not sources.matches(sponsor, aliases):
                continue
            nct = ident.get('nctId')
            day = date_text(status.get('resultsFirstPostDateStruct', {}).get('date'))
            if not nct or not day or not start.isoformat() <= day <= end.isoformat():
                continue
            design = protocol.get('designModule', {})
            conditions = protocol.get('conditionsModule', {}).get('conditions', [])
            interventions = protocol.get('armsInterventionsModule', {}).get('interventions', [])
            title = ident.get('briefTitle', nct)
            source_id = f'CT:{company["ticker"]}:{nct}:{day}'
            out[source_id] = dict(
                ticker=company['ticker'], company=company['name'], event_date=day,
                event_date_basis='ClinicalTrials.gov results first-post date',
                event_type='ClinicalTrials.gov results posted', event_title=title,
                phase='/'.join(design.get('phases', [])),
                source='ClinicalTrials.gov', source_id=source_id,
                source_url=f'https://clinicaltrials.gov/study/{nct}',
                evidence=(
                    f'Lead sponsor: {sponsor}; results first posted: {day}; '
                    f'primary completion: {status.get("primaryCompletionDateStruct", {}).get("date", "unknown")}; '
                    f'conditions: {"; ".join(conditions)}; interventions: '
                    f'{"; ".join(x.get("name", "") for x in interventions if x.get("name"))}. '
                    'Results posting may occur after the first market announcement.'
                ),
                review_required='true', review_status='unreviewed',
                review_note='Registry posting date; verify first public announcement and market timing.',
            )
        token = data.get('nextPageToken')
        if not token:
            break
        params['pageToken'] = token
    return list(out.values())


def fda_events(client, company, start, end, progress=None):
    aliases = company.get('aliases') or [company['name']]
    out = {}
    for alias in aliases:
        if not alias.strip():
            continue
        for year in range(start.year, end.year + 1):
            _progress(progress, f'{company["ticker"]} FDA Drugs@FDA: {year} ({alias})')
            year_start = max(start, dt.date(year, 1, 1))
            year_end = min(end, dt.date(year, 12, 31))
            expression = (
                f'sponsor_name:"{alias.replace(chr(34), "")}" AND '
                f'submissions.submission_status_date:['
                f'{year_start:%Y%m%d} TO {year_end:%Y%m%d}]'
            )
            base_url = 'https://api.fda.gov/drug/drugsfda.json?' + urllib.parse.urlencode({
                'search': expression, 'limit': 100,
            })
            skip = 0
            while True:
                page_url = base_url + (f'&skip={skip}' if skip else '')
                try:
                    data = client.get(page_url, as_json=True)
                except urllib.error.HTTPError as error:
                    if error.code != 404:
                        raise
                    body = json.loads(error.read().decode('utf-8', errors='replace'))
                    if body.get('error', {}).get('code') != 'NOT_FOUND':
                        raise
                    break
                results = data.get('results', [])
                total = data.get('meta', {}).get('results', {}).get('total', len(results))
                for record in results:
                    sponsor = record.get('sponsor_name', '')
                    if not sources.matches(sponsor, aliases):
                        continue
                    app_number = record.get('application_number', '')
                    for submission in record.get('submissions', []):
                        if submission.get('submission_status') != 'AP':
                            continue
                        day = date_text(submission.get('submission_status_date'))
                        if not day or not year_start.isoformat() <= day <= year_end.isoformat():
                            continue
                        number = submission.get('submission_number', '')
                        kind = submission.get('submission_type', '')
                        source_id = f'FDA:{app_number}:{kind}:{number}:{day}'
                        products = record.get('products', [])
                        product_names = ', '.join(dict.fromkeys(
                            p.get('brand_name', '') for p in products if p.get('brand_name')
                        ))
                        api_url = 'https://api.fda.gov/drug/drugsfda.json?' + urllib.parse.urlencode({
                            'search': f'application_number:"{app_number}"',
                        })
                        out[source_id] = dict(
                            ticker=company['ticker'], company=company['name'], event_date=day,
                            event_date_basis='FDA submission status date',
                            event_type='FDA submission approved', event_title=product_names or app_number,
                            phase='', source='FDA Drugs@FDA / openFDA', source_id=source_id,
                            source_url=api_url,
                            evidence=(
                                f'Sponsor: {sponsor}; application: {app_number}; '
                                f'submission: {kind} {number}; status: AP; status date: {day}; '
                                f'products: {product_names or "not supplied"}. '
                                'A status date may differ from the first market announcement.'
                            ),
                            review_required='true', review_status='unreviewed',
                            review_note='Verify approval type, source date and first public announcement.',
                        )
                skip += len(results)
                if skip >= total or not results:
                    break
                if skip >= 300:
                    raise ValueError(
                        f'FDA sponsor search for {alias} in {year} returned {total} records; '
                        'the openFDA paging limit prevents a complete collection.'
                    )
    return list(out.values())


def _local_name(element):
    return element.tag.rsplit('}', 1)[-1].lower()


def _child_text(element, parent_name, child_name):
    parent = next((node for node in element if _local_name(node) == parent_name.lower()), None)
    if parent is None:
        return ''
    child = next((node for node in parent if _local_name(node) == child_name.lower()), None)
    if child is None:
        return ''
    value = next((node for node in child if _local_name(node) == 'value'), None)
    return ((value.text if value is not None else child.text) or '').strip()


class _TolerantXmlParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = ET.Element('_document')
        self.stack = [self.root]

    def handle_starttag(self, tag, _attrs):
        node = ET.SubElement(self.stack[-1], tag.lower())
        self.stack.append(node)

    def handle_startendtag(self, tag, _attrs):
        ET.SubElement(self.stack[-1], tag.lower())

    def handle_endtag(self, tag):
        tag = tag.lower()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag.lower() == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        parent = self.stack[-1]
        if len(parent):
            child = parent[-1]
            child.tail = (child.tail or '') + data
        else:
            parent.text = (parent.text or '') + data


def _form4_root(xml_text):
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as error:
        parser = _TolerantXmlParser()
        parser.feed(xml_text)
        parser.close()
        root = parser.root
        if not any(_local_name(node) == 'ownershipdocument' for node in root.iter()):
            raise ValueError(
                f'Response is not a Form 4 ownership document; strict XML parsing failed: {error}'
            ) from error
    if not any(_local_name(node) == 'ownershipdocument' for node in root.iter()):
        raise ValueError('Response is not a Form 4 ownership document.')
    return root


def parse_form4(xml_text, filing_date, accession):
    root = _form4_root(xml_text)
    owners = []
    for owner in root.iter():
        if _local_name(owner) == 'reportingowner':
            name = _child_text(owner, 'reportingOwnerId', 'rptOwnerName')
            if name:
                owners.append(name)
    owner = '; '.join(dict.fromkeys(owners))
    transactions = []
    for transaction in root.iter():
        if _local_name(transaction) != 'nonderivativetransaction':
            continue
        code = _child_text(transaction, 'transactionCoding', 'transactionCode')
        if code not in ('P', 'S'):
            continue
        day = date_text(_child_text(transaction, 'transactionDate', 'value'))
        try:
            shares = float(_child_text(transaction, 'transactionAmounts', 'transactionShares'))
            if not math.isfinite(shares) or shares <= 0:
                continue
        except (ValueError, TypeError):
            continue
        try:
            price = float(_child_text(transaction, 'transactionAmounts', 'transactionPricePerShare'))
            if not math.isfinite(price) or price < 0:
                price = None
        except (ValueError, TypeError):
            price = None
        transactions.append(dict(
            filing_date=filing_date, transaction_date=day, code=code,
            shares=shares, price=price, owner=owner, accession=accession,
        ))
    return transactions


def insider_features(transactions, event_date):
    event_day = dt.date.fromisoformat(event_date)
    result = {}
    for window in (30, 90):
        cutoff = event_day - dt.timedelta(days=window)
        selected = [
            t for t in transactions
            if t['filing_date'] < event_date and t['transaction_date']
            and cutoff <= dt.date.fromisoformat(t['transaction_date']) < event_day
        ]
        unique = {}
        for t in selected:
            signature = (
                t.get('owner', ''), t['transaction_date'], t['code'],
                t['shares'], t.get('price'), t.get('accession', ''),
            )
            unique[signature] = t
        selected = list(unique.values())
        purchases = [t for t in selected if t['code'] == 'P']
        sales = [t for t in selected if t['code'] == 'S']
        result.update({
            f'insider_{window}d_purchase_shares': sum(t['shares'] for t in purchases),
            f'insider_{window}d_sale_shares': sum(t['shares'] for t in sales),
            f'insider_{window}d_net_shares': (
                sum(t['shares'] for t in purchases) - sum(t['shares'] for t in sales)
            ),
            f'insider_{window}d_purchase_value_usd': sum(
                t['shares'] * t['price'] for t in purchases if t.get('price') is not None
            ),
            f'insider_{window}d_sale_value_usd': sum(
                t['shares'] * t['price'] for t in sales if t.get('price') is not None
            ),
            f'insider_{window}d_purchase_transactions': len(purchases),
            f'insider_{window}d_sale_transactions': len(sales),
            f'insider_{window}d_unique_insiders': len({
                t['owner'] for t in selected if t.get('owner')
            }),
        })
    return result


def exchange_sessions(start, end):
    """Return sorted ISO session dates for the US equity schedule."""
    try:
        import exchange_calendars
    except ImportError as exc:
        raise ValueError('Install the dataset dependencies with pip install -r requirements-dataset.txt.') from exc
    calendar = exchange_calendars.get_calendar('XNYS', start=start.isoformat(), end=end.isoformat())
    return [session.date().isoformat() for session in calendar.sessions]


def price_features(prices, ticker, event_date, session_dates):
    """Require a close for each scheduled session in a window strictly before the event."""
    cutoff = bisect_left(session_dates, event_date)
    days = session_dates[max(0, cutoff - 21):cutoff]
    ticker_prices = prices.get(ticker, {})
    closes = [providers.number(ticker_prices.get(day)) for day in days]
    returns = {}
    for sessions in (1, 5, 20):
        window = closes[-(sessions + 1):]
        complete = len(window) == sessions + 1 and all(close is not None and close > 0 for close in window)
        suffix = 'session' if sessions == 1 else 'sessions'
        returns[f'price_return_{sessions}_{suffix}_pct'] = 100 * (window[-1] / window[0] - 1) if complete else None
    volatility = None
    if returns['price_return_20_sessions_pct'] is not None:
        daily = [math.log(current) - math.log(previous) for previous, current in zip(closes, closes[1:])]
        volatility = 100 * statistics.stdev(daily) * math.sqrt(252)
    returns['price_volatility_20_sessions_annualized_pct'] = volatility
    return returns


def event_labels(prices, ticker, event_date):
    move = research.event_returns(prices, ticker, event_date, session='unknown')
    if not move:
        return dict(
            label_first_close_pct=None, label_first_close_date='',
            label_fifth_close_pct=None, label_fifth_close_date='',
        )
    return dict(
        label_first_close_pct=move['r1'], label_first_close_date=move['first'],
        label_fifth_close_pct=move['r5'], label_fifth_close_date=move['fifth'] or '',
    )


def build_row(event, prices, price_source, price_note, insider_transactions=(), *, session_dates):
    day = event['event_date']
    if not date_text(day):
        raise ValueError(f'Invalid event date: {day}')
    row = {key: event.get(key, '') for key in CSV_FIELDS}
    row.update(price_features(prices, event['ticker'], day, session_dates))
    row.update(event_labels(prices, event['ticker'], day))
    row['price_data_source'] = price_source
    row['price_data_note'] = price_note
    row.update(insider_features(insider_transactions, day))
    return row


def fetch_prices(tickers, start, end, progress=None):
    start_text = (start - PRICE_LOOKBACK).isoformat()
    end_text = (end + dt.timedelta(days=16)).isoformat()
    prices = {}
    missing = []
    for index, ticker in enumerate(tickers, 1):
        _progress(progress, f'Yahoo historical prices: {ticker} ({index}/{len(tickers)})')
        history = providers.yahoo_stock(ticker).history(
            start=start_text, end=end_text, auto_adjust=True
        )
        if history is None or history.empty or 'Close' not in history:
            prices[ticker] = {}
            missing.append(ticker)
            continue
        closes = {}
        for stamp, value in history['Close'].dropna().items():
            day = stamp.date().isoformat()
            number = float(value)
            if math.isfinite(number) and number > 0:
                closes[day] = number
        prices[ticker] = closes
        if not closes:
            missing.append(ticker)
    return prices, missing


def _form4_transactions(client, cik, filings, events, progress=None,
                       cached_transactions=(), completed_accessions=(),
                       on_filing=None, label=''):
    windows = {}
    for event in events:
        event_day = dt.date.fromisoformat(event['event_date'])
        lower = (event_day - dt.timedelta(days=90)).isoformat()
        upper = event['event_date']
        windows.setdefault(event['ticker'], []).append((lower, upper))
    needed = {}
    for filing in filings:
        if filing['form'] != '4':
            continue
        day = filing['filing_date']
        if any(start <= day < end for bounds in windows.values() for start, end in bounds):
            needed[filing['accession']] = filing
    all_transactions = list(cached_transactions)
    completed = set(completed_accessions).intersection(needed)
    total = len(needed)
    if total:
        _progress(
            progress,
            f'{label} SEC Form 4 activity: {len(completed)}/{total} saved; '
            f'{total-len(completed)} remaining',
        )
    processed = len(completed)
    for accession, filing in needed.items():
        if accession in completed:
            continue
        processed += 1
        if processed == 1 or processed % 10 == 0 or processed == total:
            _progress(progress, f'{label} SEC Form 4 activity: {processed}/{total} filings')
        url = _archive_url(cik, filing['accession'], filing['accession'] + '.txt')
        try:
            raw_submission = client.get(url)
            xml = form4_xml_from_submission(raw_submission, filing['accession'])
            all_transactions.extend(parse_form4(xml, filing['filing_date'], filing['accession']))
        except (ET.ParseError, ValueError) as error:
            raise RuntimeError(
                f'Unable to parse SEC Form 4 {filing["accession"]} filed '
                f'{filing["filing_date"]} ({url}): {error}'
            ) from error
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            raise RuntimeError(
                f'Unable to download SEC Form 4 {filing["accession"]} filed '
                f'{filing["filing_date"]} ({url}): {error}'
            ) from error
        completed.add(accession)
        if on_filing:
            on_filing(all_transactions, sorted(completed))
    return all_transactions


def collect_dataset(client, companies, mapping, start, end, progress=None,
                    checkpoint=None, checkpoint_path=None):
    checkpoint = checkpoint if checkpoint is not None else {
        'source_complete': False, 'completed_companies': [], 'events': [],
        'company_filings': {}, 'insider_data': {}, 'completed_form4': {},
        'completed_insider_tickers': [],
    }
    insider_data = dict(checkpoint.get('insider_data', {}))

    def persist():
        if checkpoint_path:
            save_checkpoint(checkpoint_path, checkpoint)

    completed_companies = set(checkpoint.get('completed_companies', []))
    total_companies = len(companies)
    if not checkpoint.get('source_complete'):
        for index, company in enumerate(companies, 1):
            ticker = company['ticker'].upper()
            if ticker in completed_companies:
                _progress(progress, f'[{index}/{total_companies}] {ticker}: resuming from checkpoint')
                continue
            record = mapping.get(ticker)
            if not record:
                raise ValueError(f'{ticker} is not present in the SEC company/ticker directory.')
            _progress(progress, f'[{index}/{total_companies}] {ticker}: loading SEC filing indexes')
            sec_start = start - dt.timedelta(days=90)
            filings = all_sec_submissions(
                client, record['cik_str'], sec_start, end, progress, ticker
            )
            company_events = sec_event_rows(company, record['cik_str'], filings, start, end)
            _progress(progress, f'[{index}/{total_companies}] {ticker}: checking ClinicalTrials.gov')
            company_events.extend(clinical_trials_events(client, company, start, end, progress))
            _progress(progress, f'[{index}/{total_companies}] {ticker}: checking FDA records')
            company_events.extend(fda_events(client, company, start, end, progress))
            _progress(progress, f'[{index}/{total_companies}] {ticker}: {len(company_events)} source records')
            checkpoint.setdefault('events', []).extend(company_events)
            checkpoint.setdefault('company_filings', {})[ticker] = {
                'cik': record['cik_str'],
                'filings': filings,
            }
            checkpoint.setdefault('completed_companies', []).append(ticker)
            completed_companies.add(ticker)
            persist()
        checkpoint['source_complete'] = True
        persist()
    events = list({event['source_id']: event for event in checkpoint.get('events', [])}.values())
    by_ticker = {}
    for event in events:
        by_ticker.setdefault(event['ticker'], []).append(event)
    completed_insider_tickers = set(checkpoint.get('completed_insider_tickers', []))
    for ticker, ticker_events in by_ticker.items():
        if ticker in completed_insider_tickers:
            _progress(progress, f'{ticker} SEC Form 4 activity: resumed complete')
            continue
        filing_data = checkpoint['company_filings'][ticker]

        def save_form4_progress(transactions, accessions, company_ticker=ticker):
            checkpoint.setdefault('insider_data', {})[company_ticker] = transactions
            checkpoint.setdefault('completed_form4', {})[company_ticker] = accessions
            if len(accessions) % 10 == 0:
                persist()

        insider_data[ticker] = _form4_transactions(
            client, filing_data['cik'], filing_data['filings'], ticker_events,
            progress,
            checkpoint.get('insider_data', {}).get(ticker, []),
            checkpoint.get('completed_form4', {}).get(ticker, []),
            save_form4_progress,
            ticker,
        )
        checkpoint.setdefault('insider_data', {})[ticker] = insider_data[ticker]
        if ticker not in completed_insider_tickers:
            checkpoint.setdefault('completed_insider_tickers', []).append(ticker)
            completed_insider_tickers.add(ticker)
        persist()
    insider_data.update(checkpoint.get('insider_data', {}))
    return events, insider_data


def write_csv(path, rows):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + '.tmp')
    try:
        with temp.open('w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(rows)
        temp.replace(target)
    except Exception:
        if temp.exists():
            temp.unlink()
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Collect a review-required historical catalyst dataset for the local watchlist.'
    )
    parser.add_argument('--data-file', help='BioCatalyst data.json (defaults to the local app data file)')
    parser.add_argument('--output', default='catalyst_dataset_2010_2025.csv')
    parser.add_argument('--start-year', type=int, default=2010)
    parser.add_argument('--end-year', type=int, default=2025)
    parser.add_argument('--email', help='SEC contact email; otherwise uses the local BioCatalyst setting')
    args = parser.parse_args(argv)
    if not 1900 <= args.start_year <= args.end_year <= dt.date.today().year:
        parser.error('Choose valid years in chronological order, not later than the current year.')
    data = load_local_data(args.data_file)
    email = (args.email or data.get('settings', {}).get('email', '')).strip()
    if '@' not in email or any(c.isspace() for c in email):
        parser.error('SEC collection requires a valid contact email. Set it in BioCatalyst Settings or pass --email.')
    start, end = dt.date(args.start_year, 1, 1), dt.date(args.end_year, 12, 31)
    client = sources.Client(email)
    def report_progress(message):
        print(message, file=sys.stderr, flush=True)

    report_progress(f'Loading local watchlist from {Path(args.data_file or local_data_path())}')
    companies = data['watchlist']
    checkpoint_path = checkpoint_path_for_output(args.output)
    identity = checkpoint_identity(companies, start, end)
    checkpoint = load_checkpoint(checkpoint_path, identity)
    session_dates = exchange_sessions(start - PRICE_LOOKBACK, end)
    resumed = bool(
        checkpoint.get('completed_companies')
        or checkpoint.get('completed_form4')
        or checkpoint.get('completed_insider_tickers')
    )
    if resumed:
        report_progress(f'Resuming saved work from {checkpoint_path}')
    else:
        report_progress(f'Progress will be saved to {checkpoint_path}')
    save_checkpoint(checkpoint_path, checkpoint)
    report_progress('Fetching the SEC company directory...')
    mapping = sources.sec_tickers(client)
    report_progress(
        f'Collecting SEC, ClinicalTrials.gov, and FDA records for {len(companies)} '
        f'companies ({start.year}-{end.year})...'
    )
    events, insider_data = collect_dataset(
        client, companies, mapping, start, end, report_progress,
        checkpoint, checkpoint_path,
    )
    if not events:
        raise ValueError('No matching historical records were returned; no dataset was written.')
    report_progress(f'Collected {len(events)} candidate records; retrieving price history...')
    prices, missing = fetch_prices(
        [company['ticker'].upper() for company in companies], start, end,
        report_progress,
    )
    for ticker, days in data.get('prices', {}).items():
        prices.setdefault(ticker.upper(), {}).update(days)
    if missing:
        print('No Yahoo historical prices returned for: ' + ', '.join(missing), file=sys.stderr)
    rows = []
    for event in events:
        ticker = event['ticker']
        has_local = bool(prices.get(ticker, {}))
        if ticker in missing:
            source = 'Local closes; Yahoo history unavailable' if has_local else 'No historical close source available'
            note = 'Yahoo returned no history; local closes were used where available.'
        else:
            source = 'Yahoo Finance; local closes override matching dates'
            note = ''
        row = build_row(
            event, prices, source, note, insider_data.get(ticker, ()), session_dates=session_dates,
        )
        if row['label_first_close_pct'] is None:
            extra = 'No nearby close observations for event labels.'
            row['price_data_note'] = '; '.join(x for x in (row['price_data_note'], extra) if x)
        if any(row[key] is None for key in (
            'price_return_1_session_pct', 'price_return_5_sessions_pct',
            'price_return_20_sessions_pct',
        )):
            extra = 'Missing or invalid closes in one or more pre-event exchange session windows.'
            row['price_data_note'] = '; '.join(x for x in (row['price_data_note'], extra) if x)
        rows.append(row)
    rows.sort(key=lambda row: (row['ticker'], row['event_date'], row['source'], row['source_id']))
    report_progress(f'Writing {len(rows)} rows to {Path(args.output).resolve()}...')
    write_csv(args.output, rows)
    checkpoint_path.unlink()
    print(f'Wrote {len(rows)} rows to {Path(args.output).resolve()}')
    print('All rows require manual event/date review. SEC contact email was not written to the dataset.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
