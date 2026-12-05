# BioCatalyst 2.0 — Research terminal

Windows-first desktop application for researching upcoming clinical and regulatory events in publicly traded biopharma. Python 3.10+ and Tkinter; no mandatory third-party packages. macOS/Linux also supported where Tk is installed.

## Start on Windows

1. Extract the ZIP into a regular project folder (not inside the ZIP).
2. Install Python 3.10+ from https://www.python.org/downloads/windows/ with Tcl/Tk and the Python launcher enabled.
3. Double-click `Launch_BioCatalyst.bat` or run `py -3 app.py` in the folder.
4. In Settings, enter a contact email for SEC requests. Enable SEC EDGAR if you want filing-derived PDUFA/readout/submission/conference candidates. ClinicalTrials.gov and FDA are enabled by default.
5. Click Refresh sources. Start with a small watchlist: sources are paced and a large SEC scan can take a long time. Click Stop to cancel between requests.

### Workspaces

- **Catalyst calendar:** sortable event dates, ticker, catalyst category, phase, evidence quality, and asset/title. Select a row for full company, source excerpt, URL, date bounds, and retrieval time. Search and filter, open the original source, mark reviewed/dismissed, add manual events, export the visible list. Dates with month/quarter/half-year precision stay ranges, not exact days.
- **Watchlist:** `TICKER|Company name|Sponsor alias;Other alias` (36 starter companies). Edit sponsor aliases to include subsidiaries. Starter entries are not a verified current universe.
- **Company discovery:** load the SEC company/ticker/exchange directory with a contact email. Search all directory entries, or screen names for biopharma-related words. Select multiple rows with Ctrl/Shift and add them to the watchlist. This is market-wide directory discovery, NOT an exhaustive industry classification or automatic scan of all listed issuers. Names may be false positives; some biotech names lack the keywords. Verify company, exchange and aliases; SEC directory coverage is US-centric.
- **Company research:** select/type a ticker and Fetch SEC financials. The SEC XBRL Company Facts API provides standardized USD cash and equivalents, the most recent reported annual operating cash flow and common shares outstanding where available. The cash-only runway estimate is cash divided by monthly historical operating cash burn. It is NOT a prediction; it excludes investments, debt, capex, financing and future changes. Positive/missing cash burn produces no estimate. Non-US/IFRS, multiple-share-class and ADR data may be incomplete. Dates and source links are shown.
- **Market snapshot:** import a USD CSV into Company research. It shows share price, approximate market cap (price × SEC reported common shares), imported public float, imported annualized IV, option expiry/strike, ATM straddle premium / underlying and IV × sqrt(days/365). These are expiry-level approximations, not catalyst-specific predictions. Check quote age, share count dates, security/share class, corporate actions, option expiry, strike and bid/ask. Not a live option chain. See templates below.
- **Catalyst changes:** the sidebar counter indicates unseen local changes from successful refreshes. A stable identity with changed date bounds is logged as Date changed; review is reset. Missing rows and reappearances are logged separately. A disappearing row does NOT establish cancellation, completion or a moved date (it can result from filters, rolling horizon, source changes, etc.). Registry NCT identifiers and manual IDs support exact comparisons; SEC and IR candidate IDs are excerpt/date-derived, FDA IDs include dates, so changed disclosures can appear as a new row + an old row no longer returned, not an exact reschedule. No fuzzy cross-source matching. Mark all changes seen to clear the counter. Optional 6-hour refresh runs only while the app is open; no OS push alerts or background daemon.
- **Catalyst archive:** retains latest observed schedule, first/last seen and previous date versions even when rows drop out of a successful refresh. Archive begins with your cached v1 data and future successful refreshes; no historical database is fabricated. Record a verified actual announcement date and primary source URL on an archived row. Import historical price CSVs; results compare the last available close strictly before the event with the first and fifth available closes strictly after it. Require nearby observations, but cannot verify completeness of exchange sessions; provide complete, split-adjusted daily closes consistently. These are descriptive returns, not a backtest execution model, not abnormal returns, and do not account for event time, splits if prices unadjusted, transaction costs, or selection/survivorship bias. Export archive for further analysis.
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
4. `Ctrl+Shift+P` > **Python: Select Interpreter** > choose your installed Python or `.venv` interpreter. Under Run and Debug, choose **BioCatalyst: Run Desktop** and press F5. Use breakpoints in the left gutter to inspect values. **BioCatalyst: Dev sandbox** uses a separate `.dev-data` folder to avoid modifying your main data while testing. **BioCatalyst: Run Tests** runs the 14 automated tests. Restart the app after code changes.
5. To run manually: `py -3 tests.py` (Linux headless: `xvfb-run -a python tests.py`).

### Project structure

| File | Purpose |
|---|---|
| `app.py` | Main calendar, interface styles, settings, watchlist, cache, background refresh, filters and export |
| `sources.py` | ClinicalTrials.gov, FDA and SEC data retrieval and catalyst extraction |
| `research.py` | SEC discovery and financials, change detection, IR feed extraction, market/import and return calculations |
| `research_ui.py` | Discovery, company research, archive, alerts and feeds workspaces |
| `ibkr_quotes.py` | Optional read-only TWS stock last-trade quote exporter |
| `tests.py` | 14 synthetic fixture and GUI smoke tests |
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

14 automated tests passed under Linux/Xvfb, including original source parser tests and new research services and UI smoke checks. Tests use fixtures; no live catalysts or fake quotes are bundled. Public API calls, IR feeds, live TWS connectivity and Windows-specific visual behavior were not validated against real endpoints/Windows in this build. A live refresh may fail due to upstream schema changes, network, rate limits or access policies. Data source errors are reported rather than replaced with fabricated values.

Source documentation: [ClinicalTrials.gov API](https://clinicaltrials.gov/data-api/api), [FDA advisory committee calendar](https://www.fda.gov/advisory-committees/advisory-committee-calendar), [SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), [SEC developer resources](https://www.sec.gov/about/developer-resources).

Research software only. Review original announcements and later disclosures before using catalyst information. No trading recommendations or execution.
