import datetime as dt, tempfile, unittest, tkinter as tk, time, io
import sources as s
import research as r
import dataset as ds
import copy, pathlib
from importlib.util import find_spec
from unittest.mock import patch
from app import Store, App, parse_watchlist, straddle_expiry_pnl, option_move_for_event

D=dt.date.today()+dt.timedelta(days=40)
END=D+dt.timedelta(days=80)
DATE=D.isoformat()
COMP={'ticker':'TEST','name':'Example Therapeutics','aliases':['Example Therapeutics']}

class Fake:
    def __init__(self,responses): self.responses=iter(responses); self.calls=[]
    def get(self,url,params=None,as_json=False): self.calls.append((url,dict(params or {}))); return next(self.responses)

def trial(nct, sponsor='Example Therapeutics Inc.'):
    return {'protocolSection':{'identificationModule':{'nctId':nct,'briefTitle':'Synthetic test study'},'statusModule':{'primaryCompletionDateStruct':{'date':DATE,'type':'ESTIMATED'},'overallStatus':'RECRUITING'},'sponsorCollaboratorsModule':{'leadSponsor':{'name':sponsor}},'designModule':{'phases':['PHASE3']}}}

def fda_meeting():
    return {
        'field_start_date': D.strftime('%m/%d/%Y') + ' 09:00 AM EST',
        'field_end_date': D.strftime('%m/%d/%Y') + ' 10:00 AM EST',
        'title': '<a href="/meeting">Drug Advisory Committee</a>',
        'field_contributing_office': '',
        'field_center': 'Center for Drug Evaluation and Research',
    }

class Tests(unittest.TestCase):
    def test_straddle_expiry_payoff(self):
        quote={'bid':4,'ask':6,'strike':100}
        self.assertEqual(straddle_expiry_pnl(quote,100),-5)
        self.assertEqual(straddle_expiry_pnl(quote,95),0)
        self.assertEqual(straddle_expiry_pnl(quote,105),0)
        self.assertEqual(straddle_expiry_pnl(quote,110),5)
    def test_option_move_is_independent_of_historical_impact(self):
        event={'ticker':'TEST','end':DATE}
        quote={'ticker':'TEST','expiry':(D+dt.timedelta(days=14)).isoformat(),'spot':100,
               'bid':5,'ask':7,'stamp':'fixture','source':'Fixture'}
        result=option_move_for_event(event,quote,dt.date.today().isoformat())
        self.assertEqual(result['option_move'],'6.0% to expiry')
        self.assertEqual(result['option_move_pct'],6)
        self.assertEqual(option_move_for_event(event,None,dt.date.today().isoformat())['option_move'],'—')
    def test_intervals(self):
        self.assertEqual(s.interval('2028-02'),(dt.date(2028,2,1),dt.date(2028,2,29)))
        self.assertEqual(s.interval('Q1 2027'),(dt.date(2027,1,1),dt.date(2027,3,31)))
        self.assertEqual(s.interval('second half of 2027'),(dt.date(2027,7,1),dt.date(2027,12,31)))
        self.assertEqual(s.interval(D.strftime('%B %d, %Y')),(D,D))
    def test_public_client_retries_invalid_json(self):
        class Response:
            def __init__(self,body): self.body=body
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self,_size): return self.body
        url='https://api.example.test/records'
        with patch('sources.urllib.request.urlopen',
                   side_effect=[Response(b''),Response(b'{"ok":true}')]) as request, \
             patch('sources.time.sleep'):
            self.assertEqual(s.Client().get(url,as_json=True),{'ok':True})
            self.assertEqual(request.call_count,2)
        with patch('sources.urllib.request.urlopen',
                   side_effect=[Response(b'<html>') for _ in range(4)]), \
             patch('sources.time.sleep'):
            with self.assertRaisesRegex(ValueError,'after 4 attempts'):
                s.Client().get(url,as_json=True)
        gateway=lambda:s.urllib.error.HTTPError(
            url,504,'Gateway Timeout',{},io.BytesIO()
        )
        with patch('sources.urllib.request.urlopen',
                   side_effect=[gateway(),gateway(),gateway(),Response(b'{"ok":true}')]) as request, \
             patch('sources.time.sleep'):
            self.assertEqual(s.Client().get(url,as_json=True),{'ok':True})
            self.assertEqual(request.call_count,4)
    def test_trials_pagination_and_sponsor(self):
        c=Fake([{'studies':[trial('NCT00000001'),trial('NCT00000002','Another Sponsor')],'nextPageToken':'next'},{'studies':[trial('NCT00000003')]}]); events=s.trial_events(c,COMP,END,lambda:False)
        self.assertEqual(len(events),2); self.assertEqual(c.calls[1][1]['pageToken'],'next'); self.assertEqual(events[0]['confidence'],'Registry estimate'); self.assertEqual(events[0]['kind'],'Trial primary completion')
    def test_fda(self):
        feed=[fda_meeting(),dict(fda_meeting(),field_start_date='')]
        client=Fake([feed,'<p>Example Therapeutics Inc. drug application.</p>'])
        events=s.fda_events(client,[COMP],END,lambda:False)
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['ticker'],'TEST')
        self.assertEqual(events[0]['start'],DATE)
        self.assertEqual(events[0]['title'],'Drug Advisory Committee')
        self.assertEqual(events[0]['url'],'https://www.fda.gov/meeting')
        self.assertIn('verify sponsor',events[0]['confidence'])
        self.assertEqual(client.calls[0][0],s.FDA_CALENDAR_JSON)
        client=Fake([feed,'<p>No sponsor provided.</p>'])
        self.assertEqual(s.fda_events(client,[COMP],END,lambda:False)[0]['ticker'],'—')
    def test_fda_distinguishes_empty_feed_from_invalid_response(self):
        self.assertEqual(s.fda_events(Fake([[]]),[COMP],END,lambda:False),[])
        for response in ('<table><th>Start Date</th></table>', [{'title':'Unknown schema'}],
                         [dict(fda_meeting(),field_start_date='')]):
            with self.subTest(response=response):
                with self.assertRaisesRegex(ValueError,'FDA calendar'):
                    s.fda_events(Fake([response]),[COMP],END,lambda:False)
    def test_sec_extraction(self):
        date=D.strftime('%B %d, %Y'); text=f'The FDA has assigned a PDUFA target action date of {date} for Drug A.'; events=s.extract_candidates(text,'TEST','Example','https://example.com','2026-01-01',END); self.assertEqual(events[0]['kind'],'PDUFA candidate'); self.assertIn('review',events[0]['confidence'])
        text=f'We expect to report topline Phase III results on {date}.'; events=s.extract_candidates(text,'TEST','Example','https://example.com','2026-01-01',END); self.assertEqual(events[0]['kind'],'Trial readout candidate'); self.assertEqual(events[0]['phase'],'Phase 3')
        self.assertFalse(s.extract_candidates(f'Our annual meeting is on {date}.','TEST','Example','https://example.com','2026-01-01',END))
        self.assertFalse(s.extract_candidates(f'The previously scheduled PDUFA date of {date} has been cancelled.','TEST','Example','https://example.com','2026-01-01',END))
    def test_sec_filing_exhibit(self):
        date=D.strftime('%B %d, %Y'); filing=f'<DOCUMENT>\n<TYPE>EX-99.1\n<FILENAME>release.htm\n<TEXT><p>FDA has assigned a PDUFA goal date of {date}.</p></TEXT></DOCUMENT>'
        c=Fake([{'filings':{'recent':{'form':['8-K'],'filingDate':[s.today().isoformat()],'accessionNumber':['000123-26-000001'],'primaryDocument':['form.htm']}}},filing]); events=s.sec_events(c,COMP,{'TEST':{'cik_str':123}},END,lambda:False); self.assertEqual(len(events),1); self.assertTrue(events[0]['url'].endswith('release.htm'))
    def test_cache_on_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(folder); store.data['watchlist']=[COMP]; e=s.event('TEST','Example','Trial readout','Test','',''+DATE,'Manual','Manual','https://example.com','Test fixture','X'); store.replace('CT:TEST',[e]); store.fail('CT:TEST','network offline'); store=Store(folder); self.assertEqual(store.all_events()[0]['id'],'X'); self.assertFalse(store.data['status']['CT:TEST']['ok'])
    def test_watchlist(self):
        self.assertEqual(len(parse_watchlist('TEST|Example|Example;Alias')[0]['aliases']),2)
        with self.assertRaises(ValueError): parse_watchlist('invalid')
    def test_ui(self):
        with tempfile.TemporaryDirectory() as folder:
            root=tk.Tk(); store=Store(folder); app=App(root,store); root.update(); store.data['manual']['X']=s.event('TEST','Example','Trial readout','Synthetic test event','Phase 3',DATE,'Manual / user entered','Manual','https://example.com','Test fixture','X'); app.render(); root.update(); self.assertEqual(len(app.visible),1); app.search.set('unrelated'); self.assertEqual(len(app.visible),0); app.search.set('TEST'); self.assertEqual(len(app.visible),1); app.tree.selection_set('0'); app.mark('Dismissed'); self.assertEqual(len(app.visible),0); app.review.set('Dismissed'); app.render(); self.assertEqual(len(app.visible),1); app.close()
    def test_option_quote_chart(self):
        with tempfile.TemporaryDirectory() as folder:
            root=tk.Tk(); store=Store(folder); app=App(root,store)
            event=s.event('TEST','Example','Trial readout','Synthetic test event','Phase 3',DATE,
                          'Manual / user entered','Manual','https://example.com','Test fixture','X')
            store.data['manual']['X']=event
            store.data['straddles']['X']=dict(ticker='TEST',expiry=(D+dt.timedelta(days=14)).isoformat(),
                                              stamp='2026-01-01T12:00:00+00:00',spot=100,strike=100,
                                              bid=5,ask=7,source='Fixture')
            app.render(); root.update()
            self.assertEqual(app.visible[0]['impact'],'Insufficient history')
            self.assertEqual(app.visible[0]['option_move'],'6.0% to expiry')
            self.assertIn('option_move',app.tree['displaycolumns'])
            app.tree.selection_set('0'); app.option_quote(); root.update()
            windows=[child for child in root.winfo_children() if isinstance(child,tk.Toplevel)]
            self.assertTrue(windows)
            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)
            canvases=[widget for widget in descendants(windows[-1]) if isinstance(widget,tk.Canvas)]
            self.assertTrue(canvases)
            self.assertGreater(len(canvases[0].find_all()),10)
            windows[-1].destroy(); app.close()
    def test_option_loader_deduplicates_and_updates_quotes(self):
        with tempfile.TemporaryDirectory() as folder:
            root=tk.Tk(); store=Store(folder); store.data['settings']['provider']='IBKR'
            app=App(root,store)
            for ident in ('X','Y'):
                store.data['manual'][ident]=s.event('TEST','Example','Trial readout','Synthetic event '+ident,'Phase 3',DATE,
                    'Manual / user entered','Manual','https://example.com','Test fixture',ident)
            quote={'ticker':'TEST','expiry':(D+dt.timedelta(days=14)).isoformat(),'spot':100,'strike':100,
                   'bid':5,'ask':7,'stamp':'fixture','source':'IBKR'}
            with patch('app.providers.ibkr_quote',return_value=quote) as fetch:
                app.load_option_quotes()
                deadline=time.monotonic()+3
                while app.option_quotes_running and time.monotonic()<deadline:
                    root.update()
                    time.sleep(.01)
                root.update()
                self.assertFalse(app.option_quotes_running)
                fetch.assert_called_once_with('TEST',DATE,7497)
                self.assertEqual(store.data['straddles']['X'],quote)
                self.assertEqual(store.data['straddles']['Y'],quote)
            app.close()
    def test_option_loader_preserves_edits_made_during_refresh(self):
        with tempfile.TemporaryDirectory() as folder:
            root=tk.Tk(); store=Store(folder); store.data['settings']['provider']='IBKR'
            app=App(root,store)
            try:
                for ident in ('manual-quote','rescheduled'):
                    store.data['manual'][ident]=s.event('TEST','Example','Trial readout','Synthetic event','Phase 3',DATE,
                        'Manual / user entered','Manual','https://example.com','Test fixture',ident)
                quote=dict(ticker='TEST',expiry=(D+dt.timedelta(days=14)).isoformat(),spot=100,strike=100,
                           bid=5,ask=7,stamp='fixture',source='IBKR')
                with patch('app.providers.ibkr_quote',return_value=quote) as fetch:
                    app.load_option_quotes()
                    manual=dict(quote,spot=101)
                    del manual['source']
                    store.data['straddles']['manual-quote']=manual
                    new_date=(D+dt.timedelta(days=1)).isoformat()
                    store.data['manual']['rescheduled'].update(start=new_date,end=new_date,timing=new_date)
                    store.save()
                    deadline=time.monotonic()+3
                    while app.option_quotes_running and time.monotonic()<deadline:
                        root.update()
                        time.sleep(.01)
                    self.assertFalse(app.option_quotes_running)
                    fetch.assert_called_once_with('TEST',DATE,7497)
                self.assertEqual(store.data['straddles'],{'manual-quote':manual})
                self.assertEqual(Store(folder).data['straddles'],{'manual-quote':manual})
                self.assertIn('0/1 catalyst dates updated',app.status.cget('text'))
            finally:
                app.close()
    def test_discovery(self):
        records=r.discover(Fake([{'fields':['cik','name','ticker','exchange'],'data':[[1,'Example Therapeutics Inc.','TEST','Nasdaq'],[2,'Bank','BANK','NYSE'],[3,'Unlisted','NONE',None]]}]))
        self.assertEqual(len(records),2); self.assertTrue(records[0]['candidate']); self.assertIn('Example Therapeutics',r.company_for(records[0])['aliases'])
    def test_financials(self):
        today=s.today(); end=(today-dt.timedelta(days=40)).isoformat(); start=(today-dt.timedelta(days=404)).isoformat()
        def fact(tag,unit,rows): return {tag:{'units':{unit:rows}}}
        cash={'end':end,'filed':today.isoformat(),'val':120e6}; flow={'start':start,'end':end,'filed':today.isoformat(),'val':-60e6}
        q=dict(flow,start=(today-dt.timedelta(days=130)).isoformat(),val=-20e6)
        us={**fact('CashAndCashEquivalentsAtCarryingValue','USD',[cash]),**fact('NetCashProvidedByUsedInOperatingActivities','USD',[flow,q])}
        f=r.financials(Fake([{'facts':{'us-gaap':us,'dei':fact('EntityCommonStockSharesOutstanding','shares',[dict(cash,val=10e6)])}}]),1)
        self.assertAlmostEqual(f['runway'],24); self.assertEqual(f['shares']['val'],10e6)
        stats=r.market_stats({'price':10,'strike':10,'atm_call':1,'atm_put':2,'iv_pct':50,'as_of':today.isoformat(),'expiry':(today+dt.timedelta(days=365)).isoformat()},f)
        self.assertEqual(stats['cap'],100e6); self.assertEqual(stats['straddle_move'],30); self.assertEqual(stats['iv_move'],50)
    def test_history_changes_and_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            st=Store(folder); e=s.event('TEST','Example','Trial primary completion','Study','Phase 3',DATE,'Registry estimate','ClinicalTrials.gov','https://example.com','test','CT:TEST:1')
            st.replace('CT:TEST',[e]); st.data['review'][e['id']]='Reviewed'; e2=copy.deepcopy(e); e2['timing']=e2['start']=e2['end']=(D+dt.timedelta(days=2)).isoformat(); st.replace('CT:TEST',[e2]); self.assertEqual(st.data['changes'][0]['type'],'Date changed'); self.assertNotIn(e['id'],st.data['review']); st.fail('CT:TEST','offline'); self.assertTrue(st.data['history'][e['id']]['active']); st.replace('CT:TEST',[]); self.assertFalse(st.data['history'][e['id']]['active']); self.assertEqual(len(st.data['history'][e['id']]['versions']),1); self.assertEqual(Store(folder).data['changes'][-1]['type'],'No longer returned')
    def test_market_csv_and_returns(self):
        with tempfile.TemporaryDirectory() as folder:
            p=pathlib.Path(folder)/'market.csv'; p.write_text('ticker,as_of,source,price\nTEST,'+s.today().isoformat()+',fixture,12\n'); self.assertEqual(r.market_rows(p)['TEST']['price'],12)
            p.write_text('ticker,as_of,source,price\nTEST,'+s.today().isoformat()+',fixture,nan\n'); self.assertRaises(ValueError,r.market_rows,p)
        prices={'TEST':{'2020-01-01':10,'2020-01-02':11,'2020-01-03':12,'2020-01-06':13,'2020-01-07':14,'2020-01-08':15,'2020-01-09':16}}
        ret=r.event_returns(prices,'TEST','2020-01-02'); self.assertAlmostEqual(ret['r1'],20); self.assertAlmostEqual(ret['r5'],60)
    def test_dataset_price_features_exclude_event_and_future_closes(self):
        sessions=['2020-01-02','2020-01-03','2020-01-06','2020-01-07','2020-01-08']
        prices={'TEST':{
            '2020-01-02':10,'2020-01-03':12,'2020-01-06':1000,'2020-01-07':1100,
        }}
        features=ds.price_features(prices,'TEST','2020-01-06',sessions)
        self.assertAlmostEqual(features['price_return_1_session_pct'],20)
        labels=ds.event_labels(prices,'TEST','2020-01-06')
        self.assertEqual(labels['label_first_close_date'],'2020-01-07')
        self.assertAlmostEqual(labels['label_first_close_pct'],100*(1100/12-1))
    def test_dataset_price_features_require_complete_session_windows(self):
        month=[dt.date(2020,3,day) for day in range(1,32)]
        sessions=[day.isoformat() for day in month if day.weekday()<5]
        closes={day:100+index for index,day in enumerate(sessions[:-1])}
        features=ds.price_features({'TEST':closes},'TEST',sessions[-1],sessions)
        self.assertAlmostEqual(features['price_return_20_sessions_pct'],20)
        self.assertGreater(features['price_volatility_20_sessions_annualized_pct'],0)
        del closes[sessions[-4]]
        features=ds.price_features({'TEST':closes},'TEST',sessions[-1],sessions)
        self.assertIsNotNone(features['price_return_1_session_pct'])
        self.assertIsNone(features['price_return_5_sessions_pct'])
        self.assertIsNone(features['price_return_20_sessions_pct'])
        self.assertIsNone(features['price_volatility_20_sessions_annualized_pct'])
        stale={day:closes[day] for day in sessions[:3]}
        self.assertTrue(all(value is None for value in ds.price_features(
            {'TEST':stale},'TEST',sessions[-1],sessions
        ).values()))
    @unittest.skipUnless(find_spec('exchange_calendars'),'Dataset dependencies are not installed')
    def test_dataset_exchange_sessions_exclude_market_holidays(self):
        self.assertEqual(ds.exchange_sessions(dt.date(2020,7,2),dt.date(2020,7,6)),
                         ['2020-07-02','2020-07-06'])
    def test_form4_insider_features_use_public_filing_cutoff(self):
        xml='''<ownershipDocument>
          <reportingOwner><reportingOwnerId><rptOwnerName>Jane Insider</rptOwnerName></reportingOwnerId></reportingOwner>
          <nonDerivativeTable>
            <nonDerivativeTransaction>
              <transactionDate><value>2020-01-10</value></transactionDate>
              <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
              <transactionAmounts><transactionShares><value>10</value></transactionShares><transactionPricePerShare><value>5</value></transactionPricePerShare></transactionAmounts>
            </nonDerivativeTransaction>
            <nonDerivativeTransaction>
              <transactionDate><value>2020-01-11</value></transactionDate>
              <transactionCoding><transactionCode>A</transactionCode></transactionCoding>
              <transactionAmounts><transactionShares><value>500</value></transactionShares></transactionAmounts>
            </nonDerivativeTransaction>
            <nonDerivativeTransaction>
              <transactionDate><value>2020-01-12</value></transactionDate>
              <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
              <transactionAmounts><transactionShares><value>4</value></transactionShares><transactionPricePerShare><value>8</value></transactionPricePerShare></transactionAmounts>
            </nonDerivativeTransaction>
          </nonDerivativeTable>
        </ownershipDocument>'''
        transactions=ds.parse_form4(xml,'2020-01-13','acc-1')
        transactions.append(dict(filing_date='2020-01-20',transaction_date='2020-01-19',
                                 code='P',shares=100,price=10,owner='Late filing',accession='acc-2'))
        features=ds.insider_features(transactions,'2020-01-20')
        self.assertEqual(len(transactions),3)
        self.assertEqual(features['insider_30d_purchase_shares'],10)
        self.assertEqual(features['insider_30d_sale_shares'],4)
        self.assertEqual(features['insider_30d_net_shares'],6)
        self.assertEqual(features['insider_30d_purchase_value_usd'],50)
        self.assertEqual(features['insider_30d_sale_value_usd'],32)
    def test_form4_parser_recovers_mismatched_closing_tags(self):
        xml='''<ownershipDocument>
          <reportingOwner><reportingOwnerId><rptOwnerName>Jane Insider</rptOwnerName></reportingOwnerId></reportingOwner>
          <nonDerivativeTable><nonDerivativeTransaction>
            <transactionDate><value>2020-01-10</value></transactionDate>
            <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
            <transactionAmounts><transactionShares><value>10</value></transactionShares></transactionAmounts>
          </nonDerivativeTransaction></nonDerivativeTable>
        </ownershipdocument>'''
        transactions=ds.parse_form4(xml,'2020-01-13','acc-1')
        self.assertEqual(len(transactions),1)
        self.assertEqual(transactions[0]['shares'],10)
        self.assertEqual(transactions[0]['owner'],'Jane Insider')
        with self.assertRaisesRegex(ValueError,'not a Form 4'):
            ds.parse_form4('<html><body>SEC error</body></html>','2020-01-13','bad')
    def test_form4_fetch_uses_raw_submission_xml_not_transformed_html(self):
        xml='''<ownershipDocument>
          <nonDerivativeTable><nonDerivativeTransaction>
            <transactionDate><value>2020-01-10</value></transactionDate>
            <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
            <transactionAmounts><transactionShares><value>10</value></transactionShares></transactionAmounts>
          </nonDerivativeTransaction></nonDerivativeTable>
        </ownershipDocument>'''
        raw=f'<SEC-DOCUMENT><DOCUMENT><TYPE>4</TYPE><TEXT><XML>{xml}</XML></TEXT></DOCUMENT></SEC-DOCUMENT>'
        filing={'form':'4','filing_date':'2020-01-13',
                'accession':'0000000123-20-000001','document':'xslF345X05/form4.xml'}
        client=Fake([raw])
        saved=[]
        transactions=ds._form4_transactions(
            client,123,[filing],[{'ticker':'TEST','event_date':'2020-01-20'}],
            on_filing=lambda rows,done:saved.append((rows,done))
        )
        self.assertEqual(transactions[0]['shares'],10)
        self.assertEqual(saved[0][1],[filing['accession']])
        self.assertTrue(client.calls[0][0].endswith(
            '/000000012320000001/0000000123-20-000001.txt'
        ))
        resumed=ds._form4_transactions(
            Fake([]),123,[filing],[{'ticker':'TEST','event_date':'2020-01-20'}],
            cached_transactions=transactions,completed_accessions=[filing['accession']]
        )
        self.assertEqual(resumed,transactions)
    def test_dataset_checkpoint_roundtrip_and_identity_guard(self):
        identity=ds.checkpoint_identity([COMP],dt.date(2010,1,1),dt.date(2025,12,31))
        with tempfile.TemporaryDirectory() as folder:
            path=pathlib.Path(folder)/'dataset.checkpoint.json'
            checkpoint=ds.load_checkpoint(path,identity)
            checkpoint['completed_companies']=['TEST']
            ds.save_checkpoint(path,checkpoint)
            self.assertEqual(ds.load_checkpoint(path,identity)['completed_companies'],['TEST'])
            other=ds.checkpoint_identity([COMP],dt.date(2011,1,1),dt.date(2025,12,31))
            with self.assertRaisesRegex(ValueError,'different watchlist or date range'):
                ds.load_checkpoint(path,other)
            checkpoint['identity']=dict(identity,version=1)
            ds.save_checkpoint(path,checkpoint)
            with self.assertRaisesRegex(ValueError,'Unsupported dataset checkpoint version'):
                ds.load_checkpoint(path,identity)
    def test_dataset_collection_skips_completed_checkpoint_work(self):
        checkpoint={
            'source_complete':False,'completed_companies':['TEST'],
            'events':[{'ticker':'TEST','source_id':'fixture'}],
            'company_filings':{'TEST':{'cik':123,'filings':[]}},
            'insider_data':{'TEST':[]},'completed_form4':{'TEST':[]},
            'completed_insider_tickers':['TEST'],
        }
        events,insider=ds.collect_dataset(
            Fake([]),[COMP],{},dt.date(2010,1,1),dt.date(2025,12,31),
            checkpoint=checkpoint,
        )
        self.assertEqual(events[0]['source_id'],'fixture')
        self.assertEqual(insider['TEST'],[])
        self.assertTrue(checkpoint['source_complete'])
    def test_dataset_collects_ctgov_results_postings(self):
        study={'protocolSection':{
            'identificationModule':{'nctId':'NCT00000001','briefTitle':'Study results'},
            'statusModule':{'resultsFirstPostDateStruct':{'date':'2020-06-01'},
                            'primaryCompletionDateStruct':{'date':'2020-02-01'}},
            'sponsorCollaboratorsModule':{'leadSponsor':{'name':'Example Therapeutics Inc.'}},
            'designModule':{'phases':['PHASE3']},
            'conditionsModule':{'conditions':['Example condition']},
            'armsInterventionsModule':{'interventions':[{'name':'Drug A'}]},
        }}
        client=Fake([{'studies':[study]}])
        events=ds.clinical_trials_events(client,COMP,dt.date(2020,1,1),dt.date(2020,12,31))
        self.assertEqual(events[0]['event_date'],'2020-06-01')
        self.assertEqual(events[0]['event_date_basis'],'ClinicalTrials.gov results first-post date')
        self.assertEqual(events[0]['review_required'],'true')
        self.assertIn('first public announcement',events[0]['review_note'])
    def test_dataset_collects_fda_approval_status_records(self):
        record={'application_number':'NDA123456','sponsor_name':'Example Therapeutics Inc.',
                'products':[{'brand_name':'ExampleDrug'}],
                'submissions':[
                    {'submission_type':'ORIG','submission_number':'1','submission_status':'AP',
                     'submission_status_date':'20200615'},
                    {'submission_type':'SUPPL','submission_number':'2','submission_status':'TA',
                     'submission_status_date':'20200620'},
                ]}
        client=Fake([{'meta':{'results':{'total':1}},'results':[record]}])
        events=ds.fda_events(client,COMP,dt.date(2020,1,1),dt.date(2020,12,31))
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['event_date'],'2020-06-15')
        self.assertEqual(events[0]['event_title'],'ExampleDrug')
        self.assertEqual(events[0]['review_required'],'true')
    def test_historical_sec_submissions_include_overlapping_files(self):
        current={'filings':{
            'recent':{'form':['8-K'],'filingDate':['2010-10-01'],'accessionNumber':['recent'],
                      'primaryDocument':['recent.htm'],'items':['8.01']},
            'files':[{'name':'old.json','filingFrom':'2010-01-01','filingTo':'2010-09-30'},
                     {'name':'outside.json','filingFrom':'2009-01-01','filingTo':'2009-12-31'}],
        }}
        history={
            'form':['8-K','4'],'filingDate':['2010-03-01','2010-03-02'],
            'accessionNumber':['a','b'],'primaryDocument':['event.htm','insider.xml'],
            'items':['2.02',''],
        }
        client=Fake([current,history])
        progress=[]
        rows=ds.all_sec_submissions(client,123,dt.date(2010,1,1),dt.date(2010,12,31),
                                    progress.append,'TEST')
        self.assertEqual([(x['accession'],x['form']) for x in rows],[('recent','8-K'),('a','8-K'),('b','4')])
        self.assertEqual(rows[1]['document'],'event.htm')
        self.assertEqual(rows[1]['items'],'2.02')
        self.assertEqual(len(client.calls),2)
        self.assertIn('TEST SEC filing indexes: 1/1',progress)
        with self.assertRaisesRegex(ValueError,'SEC filing index'):
            ds.all_sec_submissions(Fake([current,{'error':'Unexpected payload'}]),123,
                                  dt.date(2010,1,1),dt.date(2010,12,31))
    def test_dataset_row_provenance_and_schema(self):
        event={'ticker':'TEST','company':'Example','event_date':'2020-01-05',
               'event_date_basis':'filing date','event_type':'test','event_title':'Event',
               'source':'fixture','source_id':'X','source_url':'https://example.com',
               'review_required':'true','review_status':'unreviewed',
               'review_note':'verify'}
        row=ds.build_row(event,{'TEST':{'2020-01-04':10,'2020-01-06':11}},
                         'fixture','',session_dates=['2020-01-03','2020-01-06'])
        self.assertEqual(tuple(row),tuple(ds.CSV_FIELDS))
        self.assertEqual(row['review_status'],'unreviewed')
        self.assertAlmostEqual(row['label_first_close_pct'],10)
    def test_ir(self):
        rss=f'<rss><channel><item><title>Example update</title><description>We expect to report topline Phase III results on {D.strftime("%B %d, %Y")}.</description><link>https://example.com/release</link></item></channel></rss>'
        events=r.ir_events(Fake([rss]),COMP,'https://example.com/feed',END,lambda:False); self.assertEqual(len(events),1); self.assertEqual(events[0]['source'],'Company IR feed'); self.assertTrue(events[0]['id'].startswith('IR:'))
    def test_research_windows(self):
        with tempfile.TemporaryDirectory() as folder:
            root=tk.Tk(); app=App(root,Store(folder)); root.update()
            for name in ('discovery','company_research','changes_window','history_window','ir_feeds'):
                getattr(app,name)(); root.update(); windows=[x for x in root.winfo_children() if isinstance(x,tk.Toplevel)]; self.assertTrue(windows); windows[-1].destroy()
            app.close()
if __name__=='__main__': unittest.main(verbosity=2)
