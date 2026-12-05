"""Optional, read-only IBKR TWS quote export. Official ibapi must be installed separately.
Run from a terminal; no orders, account access or credentials are requested.
"""
import argparse, csv, datetime as dt, math, threading, time

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ticker'); parser.add_argument('--port',type=int,default=7497); parser.add_argument('--client-id',type=int,default=71)
    parser.add_argument('--primary-exchange',default='',help='Optional primary listing exchange, e.g. NASDAQ')
    parser.add_argument('--live',action='store_true',help='Request live rather than delayed data (subscription required)')
    parser.add_argument('--output',default='ibkr_market.csv'); args=parser.parse_args()
    try:
        from ibapi.client import EClient
        from ibapi.wrapper import EWrapper
        from ibapi.contract import Contract
    except ImportError: parser.error('Install the official TWS API Python client first (see README).')
    class Client(EWrapper,EClient):
        def __init__(self):
            EWrapper.__init__(self); EClient.__init__(self,self); self.ready=threading.Event(); self.finished=threading.Event(); self.price=None; self.mode=None; self.errors=[]
        def nextValidId(self,orderId): self.ready.set()
        def marketDataType(self,reqId,marketDataType): self.mode=marketDataType
        def tickPrice(self,reqId,tickType,price,attrib):
            if tickType in (4,68) and math.isfinite(price) and price>0:
                self.price=price; self.last_tick=tickType; self.finished.set()
        def error(self,reqId,*args):
            # Newer API versions supply error time in addition to code and text.
            self.errors.append(str(args))
        def connectionClosed(self): self.finished.set()
    c=Client(); c.connect('127.0.0.1',args.port,clientId=args.client_id); thread=threading.Thread(target=c.run,daemon=True); thread.start()
    try:
        if not c.ready.wait(15): raise RuntimeError('TWS handshake timed out. Check socket settings, paper trading port and client ID.')
        contract=Contract(); contract.symbol=args.ticker.upper(); contract.secType='STK'; contract.exchange='SMART'; contract.currency='USD'
        if args.primary_exchange: contract.primaryExchange=args.primary_exchange
        c.reqMarketDataType(1 if args.live else 3); c.reqMktData(1001,contract,'',False,False,[])
        c.finished.wait(25)
        if c.price is None: raise RuntimeError('No last trade price returned. Check ticker, permissions, market session and contract. '+ ' | '.join(c.errors[-4:]))
        c.cancelMktData(1001)
        mode={1:'live',2:'frozen',3:'delayed',4:'delayed frozen'}.get(c.mode,'unknown mode')
        if c.last_tick==68 and mode not in ('delayed','delayed frozen'): mode='delayed tick'
        with open(args.output,'w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f); writer.writerow(['ticker','as_of','source','price']); writer.writerow([contract.symbol,dt.date.today().isoformat(),f'IBKR last trade ({mode}); retrieval date, trade time not verified',c.price])
        print(f'Saved {args.output}. Import in Company research. Last trade may be stale.')
    finally: c.disconnect(); thread.join(timeout=2)
if __name__=='__main__': main()
