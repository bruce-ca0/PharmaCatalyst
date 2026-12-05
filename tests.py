import datetime as dt, tempfile, unittest, tkinter as tk
import sources as s
import research as r
import copy, pathlib
from app import Store, App, parse_watchlist

D=dt.date.today()+dt.timedelta(days=40)
END=D+dt.timedelta(days=80)
DATE=D.isoformat()
COMP={'ticker':'TEST','name':'Example Therapeutics','aliases':['Example Therapeutics']}

class Fake:
    def __init__(self,responses): self.responses=iter(responses); self.calls=[]
    def get(self,url,params=None,as_json=False): self.calls.append((url,dict(params or {}))); return next(self.responses)

def trial(nct, sponsor='Example Therapeutics Inc.'):
    return {'protocolSection':{'identificationModule':{'nctId':nct,'briefTitle':'Synthetic test study'},'statusModule':{'primaryCompletionDateStruct':{'date':DATE,'type':'ESTIMATED'},'overallStatus':'RECRUITING'},'sponsorCollaboratorsModule':{'leadSponsor':{'name':sponsor}},'designModule':{'phases':['PHASE3']}}}

class Tests(unittest.TestCase):
    def test_intervals(self):
        self.assertEqual(s.interval('2028-02'),(dt.date(2028,2,1),dt.date(2028,2,29)))
        self.assertEqual(s.interval('Q1 2027'),(dt.date(2027,1,1),dt.date(2027,3,31)))
        self.assertEqual(s.interval('second half of 2027'),(dt.date(2027,7,1),dt.date(2027,12,31)))
        self.assertEqual(s.interval(D.strftime('%B %d, %Y')),(D,D))
    def test_trials_pagination_and_sponsor(self):
        c=Fake([{'studies':[trial('NCT00000001'),trial('NCT00000002','Another Sponsor')],'nextPageToken':'next'},{'studies':[trial('NCT00000003')]}]); events=s.trial_events(c,COMP,END,lambda:False)
        self.assertEqual(len(events),2); self.assertEqual(c.calls[1][1]['pageToken'],'next'); self.assertEqual(events[0]['confidence'],'Registry estimate'); self.assertEqual(events[0]['kind'],'Trial primary completion')
    def test_fda(self):
        table=f'<table><tr><td>{D.strftime("%m/%d/%Y")} 09:00 AM</td><td>10:00 AM</td><td><a href="/meeting">Drug Advisory Committee</a></td><td>CDER</td></tr></table>'
        c=Fake([table,'<p>Example Therapeutics Inc. drug application.</p>']); events=s.fda_events(c,[COMP],END,lambda:False); self.assertEqual(events[0]['ticker'],'TEST'); self.assertIn('verify sponsor',events[0]['confidence'])
        c=Fake([table,'<p>No sponsor provided.</p>']); events=s.fda_events(c,[COMP],END,lambda:False); self.assertEqual(events[0]['ticker'],'—')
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
