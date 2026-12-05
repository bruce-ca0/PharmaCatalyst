# BioCatalyst 2.0 — Research terminal

Windows-first desktop application for researching upcoming clinical and regulatory events in publicly traded biopharma. Python 3.10+ and Tkinter; no mandatory third-party packages. macOS/Linux also supported where Tk is installed.

## Start on Windows

1. Extract the ZIP into a regular project folder (not inside the ZIP).
2. Install Python 3.10+ from https://www.python.org/downloads/windows/ with Tcl/Tk and the Python launcher enabled.
3. Double-click `BioCatalyst.pyw` for a console-free launch. For Start menu access, keep the extracted folder in a permanent location and double-click `Install Start Menu Shortcut.pyw` once. Rerun it if you move the folder.
4. In Settings, enter a contact email for SEC requests. Enable SEC EDGAR if you want filing-derived PDUFA/readout/submission/conference candidates. ClinicalTrials.gov and FDA are enabled by default.
5. Click Refresh sources. Start with a small watchlist: sources are paced and a large SEC scan can take a long time. Click Stop to cancel between requests.

### Workspaces

- **Catalyst calendar:** sortable event dates, ticker, catalyst category, phase, evidence quality, and asset/title. Select a row for full company, source excerpt, URL, date bounds, and retrieval time. Search and filter, open the original source, mark reviewed/dismissed, add manual events, export the visible list. Dates with month/quarter/half-year precision stay ranges, not exact days.
- **Watchlist:** `TICKER|Company name|Sponsor alias;Other alias` (36 starter companies). Edit sponsor aliases to include subsidiaries. Starter entries are not a verified current universe.
- **Company discovery:** load the SEC company/ticker/exchange directory with a contact email. Search all directory entries, or screen names for biopharma-related words. Select multiple rows with Ctrl/Shift and add them to the watchlist. This is market-wide directory discovery, NOT an exhaustive industry classification or automatic scan of all listed issuers. Names may be false positives; some biotech names lack the keywords. Verify company, exchange and aliases; SEC directory coverage is US-centric.
- **Company research:** select/type a ticker and Fetch SEC financials. The SEC XBRL Company Facts API provides standardized USD cash and equivalents, the most recent reported annual operating cash flow and common shares outstanding where available. The cash-only runway estimate is cash divided by monthly historical operating cash burn. It is NOT a prediction; it excludes investments, debt, capex, financing and future changes. Positive/missing cash burn produces no estimate. Non-US/IFRS, multiple-share-class and ADR data may be incomplete. Dates and source links are shown.
- **Option quote:** select a mapped catalyst and fetch or manually enter an ATM call/put snapshot for the first expiry after its date. The quote window includes an illustrative long-straddle expiration payoff per share, calculated from the combined bid/ask midpoint. It is not a full options chain or a catalyst-day forecast; it excludes fees and other trading costs.
- **Option-implied move:** a separate calendar column shows the ATM straddle midpoint as a percentage of spot, through the quote’s expiry. On launch, cached option quotes show immediately and the selected provider refreshes one quote per unique ticker/catalyst end date in the background. This uses cached catalyst rows within the calendar horizon; it does not refresh event sources. Use **Refresh option moves** after refreshing sources or to update quotes later. Manual quotes are preserved. Provider access or missing-data errors appear in the status bar; Tradier startup refresh needs `TRADIER_SANDBOX_TOKEN` or `TRADIER_TOKEN` in the environment.
- **Historical impact:** this remains separate from the options estimate. It is the median absolute first-close move from at least three earlier recorded announcements for the same ticker and catalyst type. With fewer examples it shows Insufficient history. Historical returns use local price history and recorded actual announcement dates/sessions; they can include the effects of other news and do not predict direction.
- **Market snapshot:** import a USD CSV into Company research. It shows share price, approximate market cap (price × SEC reported common shares), imported public float, imported annualized IV, option expiry/strike, ATM straddle premium / underlying and IV × sqrt(days/365). These are expiry-level approximations, not catalyst-specific predictions. Check quote age, share count dates, security/share class, corporate actions, option expiry, strike and bid/ask. Not a live option chain. See templates below.
- **Catalyst changes:** the sidebar counter indicates unseen local changes from successful refreshes. A stable identity with changed date bounds is logged as Date changed; review is reset. Missing rows and reappearances are logged separately. A disappearing row does NOT establish cancellation, completion or a moved date (it can result from filters, rolling horizon, source changes, etc.). Registry NCT identifiers and manual IDs support exact comparisons; SEC and IR candidate IDs are excerpt/date-derived, FDA IDs include dates, so changed disclosures can appear as a new row + an old row no longer returned, not an exact reschedule. No fuzzy cross-source matching. Mark all changes seen to clear the counter. Optional 6-hour refresh runs only while the app is open; no OS push alerts or background daemon.
- **Catalyst archive:** retains latest observed schedule, first/last seen and previous date versions even when rows drop out of a successful refresh. Archive begins with your cached v1 data and future successful refreshes; no historical database is fabricated. Record a verified actual announcement date and primary source URL on an archived row. Import historical price CSVs; results compare the last available close strictly before the event with the first and fifth available closes strictly after it. Require nearby observations, but cannot verify completeness of exchange sessions; provide complete, split-adjusted daily closes consistently. These are descriptive returns, not a backtest execution model, not abnormal returns, and do not account for event time, splits if prices unadjusted, transaction costs, or selection/survivorship bias. Export archive for further analysis.
- **Historical catalyst dataset.** Install the collector dependencies with `py -3 -m pip install -r requirements-dataset.txt`. Set an SEC contact email in BioCatalyst Settings or pass `--email`, then run `py -3 dataset.py --output catalyst_dataset_2010_2025.csv` to collect the local watchlist's 2010–2025 SEC 8-K filings, FDA Drugs@FDA approved submissions and ClinicalTrials.gov results postings.

  The collector prints progress by company, source, filing batch and price-history ticker. It saves progress beside the output as a `.checkpoint.json` file and removes it after a successful export. Resuming requires the same watchlist, date range and checkpoint version. Use a new output filename to start a fresh collection if you have a version 1 checkpoint, which may reference incomplete SEC filing histories.

  The collector writes a standalone CSV. It uses adjusted Yahoo daily closes and overrides matching dates with local closes. The 1/5/20-session returns and 20-session annualized volatility require a valid close for every scheduled session in their respective windows, using the NYSE calendar for U.S. equities. All predictor windows end before the source event date. Labels use the first and fifth available closes strictly after that date when nearby data exists. Missing values appear as blank cells. Form 4 features count open-market P/S transactions in the prior 30/90 calendar days whose filings were public before the event date. Awards and option exercises are excluded.

  Rows retain the source ID, URL, date basis and review flags. SEC filing dates, FDA status dates and registry results-posting dates may differ from the first market announcement. Every row is marked unreviewed and requires human verification. The export uses today's watchlist, which introduces survivorship bias. FDA sponsor searches exceeding the paging limit fail explicitly.
- **Investor relations feeds:** enter official public HTTPS RSS/Atom URLs as `TICKER|URL`. Include only watched issuers. The next normal refresh examines up to 50 entries per configured feed, using the same conservative disclosure extraction as SEC. Feed text may be truncated, not all companies have feeds, and this is not arbitrary IR website crawling. Original releases must be reviewed.
- **Source health:** failures retain old cache. No data from a source is not proof that no catalyst exists. ClinicalTrials.gov primary completion estimates are data-collection milestones, not results releases. SEC/IR extraction is heuristic, does not reliably resolve asset identity and can miss/duplicate events; FDA sponsor matching must be checked.

## VS Code setup

1. Install Visual Studio Code and Microsoft's Python and Python Debugger extensions. The included `.vscode/extensions.json` suggests both.
2. Extract this project, open VS Code, choose **File > Open Folder**, and select the folder that contains `app.py`, `research.py`, etc. (Do not open the ZIP.)
3. Open **Terminal > New Terminal**. On Windows run:

   ```powershell
   py -3 --version
   py -3 app.py
   ```

   Optional isolated environment: `py -3 -m venv .venv`, then run `.\.venv\Scripts\python.exe app.py`. No dependency installation is needed for the main app. On macOS/Linux use `python3` and install Tk if missing.
4. `Ctrl+Shift+P` > **Python: Select Interpreter** > choose your installed Python or `.venv` interpreter. Under Run and Debug, choose **BioCatalyst: Run Desktop** and press F5. Use breakpoints in the left gutter to inspect values. **BioCatalyst: Dev sandbox** uses a separate `.dev-data` folder to avoid modifying your main data while testing. **BioCatalyst: Run Tests** runs the automated test suite.
5. To run manually: `py -3 tests.py` (Linux headless: `xvfb-run -a python tests.py`).

### Project structure

| File | Purpose |
|---|---|
| `app.py` | Main calendar, interface styles, settings, watchlist, cache, background refresh, filters and export |
| `sources.py` | ClinicalTrials.gov, FDA and SEC data retrieval and catalyst extraction |
| `research.py` | SEC discovery and financials, change detection, IR feed extraction, market/import and return calculations |
| `dataset.py` | Historical catalyst collection, leakage-aware feature/label building and CSV export |
| `research_ui.py` | Discovery, company research, archive, alerts and feeds workspaces |
| `ibkr_quotes.py` | Optional read-only TWS stock last-trade quote exporter |
| `tests.py` | Synthetic fixture and GUI smoke tests |
| `.vscode/` | Run/debug configurations and recommended extensions |
| `examples/` | Empty CSV templates and IR feed format |

## Data import formats

**Market CSV** (`examples/market_template.csv`): required columns `ticker,as_of,source`; optional `price,float_shares,iv_pct,expiry,strike,atm_call,atm_put`. Dates YYYY-MM-DD. Prices and premiums are USD per share; float is raw shares (not millions), IV in percentage points (e.g. 80 means 80%). Option inputs require expiry. The straddle metric is only calculated for a strike within 5% of the stock price. One row per ticker; new imports replace the existing snapshot for that ticker, not merge different-date quotes. Missing fields are left blank. The import rejects invalid dates and nonpositive/nonfinite values. Use an expiry after the catalyst if comparing options to a catalyst window. Quote source and date are shown; quotes are not auto-refreshed.

**Historical prices** (`examples/historical_prices_template.csv`): `ticker,date,close` with full ticker, YYYY-MM-DD, and positive split-adjusted daily closing price, consistent currency. Imports merge by ticker/date; duplicate dates overwrite previous prices. Only actual event dates entered with a primary source are used for return analysis.

## Optional Interactive Brokers quote bridge

This optional first integration retrieves a USD stock last-trade price from a locally running TWS/IB Gateway and writes a compatible market CSV. It has no order placement, trading or account access code. It does not automatically fetch IV, options chains, float or historical prices. The rest of the app works without IBKR.

1. Download the official TWS API Python client from IBKR and install it into the interpreter you selected in VS Code (from its `source/pythonclient` directory, follow current official installation instructions). Do not rely on an unofficial package with an outdated version.
2. Launch TWS, preferably paper trading. In Global Configuration > API > Settings, enable socket clients; keep **Read-Only API** enabled, restrict connections to localhost, and verify the port. TWS paper port is often 7497 but your settings govern.
3. In the project terminal run `py -3 ibkr_quotes.py YOUR_TICKER --port 7497 --output ibkr_market.csv` (replace YOUR_TICKER with the correct ticker). It requests delayed data by default; `--live` requests live data if entitled. Use `--primary-exchange NASDAQ` or another correct primary exchange when needed. If you're using a virtual environment, use its Python executable instead.
4. Import the resulting CSV in Company research. It contains a last trade, not necessarily a current executable quote. The date is the retrieval date; actual trade time is not verified, and delayed/frozen data may be stale. Data permissions, TWS build, contract matching and connectivity affect availability. This optional integration was not connected to a real brokerage account in testing.

IBKR official docs: https://www.interactivebrokers.com/docs/tws-api/doc/quick-start/requesting-market-data and https://www.interactivebrokers.com/campus/trading-lessons/installing-configuring-tws-for-the-api/

## Local data, migration and tests

Default storage: `%LOCALAPPDATA%\BioCatalyst\data.json` (Windows), `~/.biocatalyst/data.json` elsewhere. Set `BIOCATALYST_HOME` to override. Back up that folder before upgrading from v1; v2 reads the existing cache, watchlist, review flags and settings, initializes new fields, and saves in the expanded schema. No telemetry. The SEC contact email is stored locally and sent as part of the SEC User-Agent. Do not run multiple app instances against the same folder. To keep v1 and v2 independent, use different `BIOCATALYST_HOME` paths. Do not downgrade a v2 cache into v1 without a backup because v1 can discard new fields on save.

The automated tests cover source parsing, research services, historical dataset calculations and Tkinter smoke checks. GitHub Actions runs the suite on Windows with Python 3.10 and 3.12. Install `requirements-dataset.txt` to include the exchange calendar check when running the tests locally. Source and quote tests use fixtures.

Source documentation: [ClinicalTrials.gov API](https://clinicaltrials.gov/data-api/api), [FDA advisory committee calendar](https://www.fda.gov/advisory-committees/advisory-committee-calendar), [SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), [SEC developer resources](https://www.sec.gov/about/developer-resources).

Research software only. Review original announcements and later disclosures before using catalyst information. No trading recommendations or execution.

### Catalyst estimates and outcomes

Select an event for its comparable dates, source URLs, signed returns and close dates. Historical estimates require three distinct earlier dates for the same ticker and event type; sparse histories show Insufficient history. The option-implied move is a separate estimate. Previous preset forecasts remain labeled in the archive. In the archive, import daily closes and record the actual release date and exchange-local session. Premarket and intraday use the previous close through that day's close; intraday includes trading before the news. Afterhours uses that day's close through the next observed close. Unknown timing uses closes strictly before and after the date. Missing announcement-day prices fall back to the wider window.

The first available historical estimate observed for a future mapped event is saved locally. The archive and archive export show it beside the realized return, provided the estimate predates the actual announcement. Existing past events have no retrospective forecast.

Option quote accepts manually observed same-strike call and put quotes; choose the strike closest to spot. Example input format: 2027-03-19, 2026-12-04T15:45:00-05:00, 50, 50, 2.10, 2.30, 1.90, 2.10. The quote window shows spot, strike, expiry and straddle midpoint, plus an illustrative long-straddle payoff at expiry with break-even levels. The expiry-level move remains the sum of the two midpoints divided by spot. Quotes update when re-entered.

Verify date records a company source for the selected exact date. Schedule changes on watched tickers appear after refresh; matching normalized titles, type and date transitions on the same day share one alert. Different source titles can produce separate alerts.

### Fetching online option quotes
Select a future mapped catalyst, open Option quote, choose the Tradier environment matching your token and click **Fetch / refresh quote**. Obtain a token from your Tradier account's API settings. Sandbox data is delayed. The app remembers successful credentials in memory for the current session; it can also read TRADIER_SANDBOX_TOKEN or TRADIER_TOKEN. It selects the first expiry strictly after the window to allow for an after-close announcement, then finds the nearest common standard strike. The quote time is the oldest available side timestamp across the four prices when all four are supplied. Closed markets may show older quotes. Saved quotes are snapshots; click **Fetch / refresh quote** again to update. Manual entry is available in the same dialog.

### Market-data providers
Click Install Yahoo support in the quote or company window to install yfinance for the running interpreter, or run Install_Quote_Providers.bat once on Windows (or install yfinance and ib_async in the Python environment running the app). Settings selects the default provider for the Option quote window. Yahoo Finance uses yfinance for personal research and requires no key. Use Company research → Fetch Yahoo price & history to retrieve price, capitalization and up to one year of closing prices; existing imported closes take priority. The quote panel includes Yahoo IV, volume and open interest when supplied.

For IBKR, start TWS or IB Gateway, enable the read-only socket API and enter its port in Settings (default 7497). The app connects to localhost with client ID 83. Market data permissions apply. Tradier and manual entry are also available. Quote retrieval time and exchange quote time can differ.
