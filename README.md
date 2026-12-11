# Warren

*Patient, plain-spoken stock research: wonderful businesses at sensible prices.*

Warren pulls fundamentals and market data from **free** sources, screens a stock universe with
Buffett/Munger-style principles (durable returns on capital, conservative balance sheets, honest
capital allocation, a margin of safety), and produces a **ranked, fully explained** list of
long-term candidates. It comes with a CLI and a Streamlit web app that share one engine and one cache.

> **Educational research, not financial advice.** Warren does not predict returns. It is an independent
> tool inspired by Warren Buffett's and Charlie Munger's published investing principles and is **not
> affiliated with or endorsed by** either of them or Berkshire Hathaway.

---

## Screenshots

| Dashboard (light) | Dashboard (dark) |
|---|---|
| ![Dashboard](docs/screenshots/dashboard-light.png) | ![Dashboard dark](docs/screenshots/dashboard-dark.png) |

| Stock deep dive | Valuation tab |
|---|---|
| ![Deep dive](docs/screenshots/deep-dive.png) | ![Valuation](docs/screenshots/dd-valuation.png) |

| Screener | Control Room |
|---|---|
| ![Screener](docs/screenshots/screener.png) | ![Control room](docs/screenshots/control-room.png) |

More in [`docs/screenshots/`](docs/screenshots/). They were captured with a local dataset; your numbers will differ.

---

## Quick start

Requires **Python 3.11+**. Everything below is free.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env        # Windows: copy .env.example .env
# edit .env: at minimum set SEC_USER_AGENT_EMAIL (see below)

python -m warren run --top 10        # CLI: fetch, score, rank, write reports/YYYY-MM-DD.md
streamlit run app.py                 # Web UI at http://localhost:8501
```

The first run fetches the default ~50-ticker universe (about 2 minutes, paced for free tiers).
Later runs reuse the cache and take seconds.

---

## Free data sources and keys

Every key is optional except the SEC email, and Warren degrades gracefully when one is missing.
Keys live in `.env`, never in code; the UI shows only *set* or *missing*, never the values.

| Variable | Source | Needed for | How to get it (free) |
|---|---|---|---|
| `SEC_USER_AGENT_EMAIL` | SEC EDGAR | 10 years of fundamentals, SIC codes, 10-K text | No signup. SEC [requires](https://www.sec.gov/os/accessing-edgar-data) a contact email in the User-Agent; put yours here. |
| `FRED_API_KEY` | FRED (St. Louis Fed) | 10y Treasury (DCF discount floor), macro panel | [Request a key](https://fred.stlouisfed.org/docs/api/api_key.html) with a free account. Without it Warren uses FRED's public CSV download. |
| `FINNHUB_API_KEY` | Finnhub | Company news (optional) | [finnhub.io/register](https://finnhub.io/register), free tier, no card. Falls back to Yahoo headlines. |
| `FMP_API_KEY` | Financial Modeling Prep | Profile/price fallback (optional) | [Free plan](https://site.financialmodelingprep.com/developer/docs), 250 calls/day, tracked in code. |
| `ALPHAVANTAGE_API_KEY` | Alpha Vantage | Last-resort quote fallback (optional) | [Free key](https://www.alphavantage.co/support/#api-key), 25 calls/day, tracked in code. |
| `GEMINI_API_KEY` | Google Gemini | Optional qualitative LLM review | [Google AI Studio](https://aistudio.google.com/app/apikey) free tier. |
| `OLLAMA_HOST` | Ollama (local) | Optional qualitative LLM review, fully offline | [Install Ollama](https://ollama.com), then `ollama pull llama3.1:8b`. Default `http://localhost:11434`. |

**yfinance** (unofficial Yahoo Finance wrapper) needs no key. It supplies prices, monthly price
history, splits, market cap, volume, and cross-check figures. Warren caches it aggressively and
paces requests.

No paid APIs, no paid tiers, and no web scraping beyond SEC's own public filing documents.

---

## Usage

### CLI

```bash
python -m warren run --universe default50 --top 10     # the main command
python -m warren run --universe sp500 --top 10         # incremental: fetches a batch, ranks what's loaded
python -m warren run --universe "AAPL,KO,COST" --no-fetch
python -m warren run --universe my_list.csv --show-excluded
python -m warren analyze KO                            # one-ticker deep dive in the terminal
python -m warren fetch --universe sp500 --max-fetch 100
python -m warren status                                # queue progress, daily budgets, key status (set/missing)
python -m warren packet KO > ko_packet.md              # research packet to paste into any LLM chat
python -m warren chat                                  # interactive "Ask Warren" session
python -m warren chat "what's coca-cola worth right now?"
python -m warren backtest --top 10 --start-year 2016   # point-in-time screen vs SPY (cached data only)
python -m warren refresh-sp500                         # update the bundled constituents list
```

`warren ...` also works after `pip install -e .`. Universes: `default50`, `sp500`, a path to a `.txt`
or `.csv` file (with a `Symbol` or `Ticker` column), or an inline comma-separated list.

### Web app (`streamlit run app.py`)

| Page | What it does |
|---|---|
| **Dashboard** | Top-N leaderboard with score, verdict badge, margin-of-safety bar and a one-line "why" for every pick; "The case for each pick" (why it ranks there, the case for owning it, what the price implies, what could make it wrong, bottom line); **🔄 Refresh live prices** re-prices every stock at the latest quote (time-stamped), re-scores and re-ranks the leaderboard with ▲/▼ rank-change arrows ("Use last close" switches back); macro snapshot, Too Hard Pile, report download |
| **Ask Warren** | Chat about any stock: why it ranks where it does, what it's worth at today's live price, risks, history, news, comparisons, the economy (see below) |
| **Stock Deep Dive** | The same plain-English case, then the score breakdown and radar, 10-year charts, DCF scenarios, sensitivity grid, red/green flags, research packet with copy button, raw data |
| **Screener** | Filter by score, ROIC, margin of safety, leverage, sector, and verdict; sort; export CSV |
| **Compare** | 2–4 tickers side by side: radar overlay, metrics table, price vs. intrinsic value |
| **Control Room** | Live sliders for weights and DCF assumptions, universe picker and CSV upload, background fetch queue with progress, API budgets, key status |
| **Watchlist** | Pin tickers, track score changes over time, "newly cheap" alerts |
| **Time Machine** | Optional point-in-time backtest vs. SPY, with caveats |
| **About** | Methodology, every scoring rule, data sources, limitations, disclaimer |

The app has a light "shareholder letter" theme and a dark charcoal-and-gold theme (toggle in the
sidebar). Verdicts always carry an icon and a text label, never color alone.

---

## How the analysis works

1. **Fundamentals (SEC EDGAR XBRL).** About 10 fiscal years from 10-K/20-F filings. The latest-filed
   value wins, so restatements apply (and are flagged). Per-share data is split-adjusted. Concept
   fallbacks cover filers that use different tags.
2. **Cross-check.** EDGAR revenue and net income are compared against Yahoo's figures; differences
   above 10% are flagged.
3. **Metrics.** ROE, ROIC, gross/operating/net margins and their stability, revenue and EPS growth
   consistency, FCF, owner earnings, FCF conversion, debt/equity, net debt/EBITDA, interest coverage,
   current ratio, share-count trend, dividend coverage, the retained-earnings "$1 test", and P/E,
   P/FCF, and EV/EBIT versus the company's own history and its sector (within the loaded universe).
4. **Hard filters** (excluded with a logged reason, visible as the "Too Hard Pile"): fewer than 5
   years of data, repeated negative FCF, excessive leverage, illiquidity, small market cap, and
   banks/insurers (SIC 6000–6411, 6798). Standard metrics don't fit financials.
5. **Score (0–100).** Business Quality 35, Financial Strength 25, Capital Allocation 15, Valuation 25.
   Each component averages transparent sub-metrics that are linearly interpolated between a "bad"
   and a "good" threshold. **Missing data scores 25/100, never as good**, and is shown as "—". Every
   rule and threshold is listed on the About page.
6. **Valuation.** A conservative two-stage owner-earnings DCF (owner earnings = net income + D&A −
   maintenance capex ≈ min(capex, D&A)). It runs bear/base/bull scenarios, floors the discount rate
   at the 10y Treasury + 4%, and fades growth to a terminal rate. It reports an intrinsic value
   range, margin of safety versus the base case, a sensitivity grid, and flags any scenario that
   relies on aggressive growth, terminal, or discount assumptions.
7. **Verdict** (icon + label): 🏰 Wide Moat, Fair Price · 👑 Wonderful, Not Cheap · 🏯 Fair Castle ·
   🚬 Cigar Butt · 🤔 On the Fence · 📥 Too Hard Pile.

### Ask Warren (chat agent)

The **Ask Warren** page (and `python -m warren chat`) answers questions using Warren's own data tools:
live quote, full analysis, leaderboard, comparison, 10-year financial history, news, 10-K excerpts,
macro data, and methodology.

- **Prices are live.** A fresh Yahoo quote (1-minute bars) is fetched when you ask, reused for at most
  `live_quote_seconds`, and shown with its last-trade time. Margin of safety, multiples, implied growth,
  and the thesis are recomputed at that price. Intrinsic values come from SEC filings and don't move
  intraday. Free quotes can lag the exchange by up to ~15 minutes, and Warren says so.
- **Numbers come from tools, never from model memory.** The AI is instructed to call tools before
  answering. Any number in a reply that doesn't match the data it looked up is flagged under the
  answer. Every lookup is listed in "Data Warren looked up".
- **No buy/sell calls.** "Should I buy X?" gets the evidence on both sides, not a recommendation.
- **Three modes, all free** (`chat_provider: auto` picks automatically):
  1. **Gemini**: set `GEMINI_API_KEY` ([free key](https://aistudio.google.com/app/apikey)). Full conversation with tool calling.
  2. **Ollama**: install [Ollama](https://ollama.com), run `ollama pull llama3.1:8b`, and leave it running.
     Fully local; on a CPU-only machine expect slow answers.
  3. **Offline** (no setup): answers common questions (tell me about X, what's it worth, risks,
     compare, top picks, what's cheap, news, history, Treasury yields, methodology) straight from the
     data, using the same tools. It also understands follow-ups like "what could go wrong with it?".

### Optional LLM layer (`llm_provider` in `config.yaml`)

- `none` (default): Warren builds a **research packet** with its computed metrics, 10-K excerpts
  (Business, Risk Factors, MD&A), recent headlines, and strict instructions. You paste it into any
  free chat assistant using the **Copy research packet** button or `warren packet`.
- `ollama` or `gemini`: the packet is sent to the model, and the answer must be JSON matching a
  Pydantic schema (moat, management, risks, bear case, per-answer confidence). Prompts require the
  model to use only the provided data and to say "insufficient data" rather than guess. Any number in
  the answer that isn't in the packet is flagged as unverified.
- The qualitative score adjustment (at most ±`qualitative_max_adjustment`, default 10) is applied
  **only** when a provider is enabled, and only to tickers you have actually run an assessment on
  (Deep Dive, Research packet tab). It is always shown separately from the quantitative score.

---

## Configuration (`config.yaml`)

Everything that affects a result lives here; the UI's Control Room overrides it per session.

| Section | Key settings |
|---|---|
| top level | `universe`, `top`, `llm_provider` (`none`/`ollama`/`gemini`), `chat_provider` (`auto`/`none`/`ollama`/`gemini`), `chat_max_tool_steps`, `live_quote_seconds`, `ollama_model`, `gemini_model`, `missing_metric_points`, `qualitative_max_adjustment`, `crosscheck_tolerance`, `use_system_cert_store` |
| `weights` | the four component weights (normalized automatically) |
| `dcf` | owner-earnings basis, growth mode, stage lengths, `treasury_spread_floor`, bear/base/bull `growth_multiplier`/`growth_cap`/`discount_rate`/`terminal_growth`, aggressive-assumption thresholds |
| `filters` | `min_years_of_data`, negative-FCF tolerance, max D/E and net debt/EBITDA, min dollar volume and market cap, financial SIC ranges |
| `cache` | fundamentals 7 days, prices 1 day, 10-K text 30 days, macro 1 day, news 12 hours |
| `rate_limits` | per-source pacing and daily budgets, `fetch_batch_size` |

---

## Rate limits, caching, and incremental fetching

- **Cache.** SQLite at `data/warren.sqlite` (compressed JSON) with per-source TTLs. When a refresh
  fails, Warren falls back to stale cached data and says so.
- **Pacing.** SEC EDGAR at 8 requests/second (SEC's limit is 10). Yahoo with a 1.5 s delay between
  tickers. Finnhub at 55/minute. FMP (250/day) and Alpha Vantage (25/day) have daily budgets
  persisted in the database, so restarts can't overspend them.
- **Retries.** Exponential backoff with jitter on 429/5xx. A failing ticker is marked failed or
  partial and never stops the run.
- **Incremental queue.** Each run fetches at most `fetch_batch_size` (60) tickers that are missing or
  stale, persists queue status, and **ranks whatever is loaded**. Run it again, or leave the Control
  Room's background fetcher running, to work through the S&P 500 (about 10 runs, roughly 2 minutes
  each).

---

## Outputs

`reports/YYYY-MM-DD.md` (also downloadable in the UI) includes the run timestamp, data timestamps,
sources, every assumption used, the top-N with scores, valuation ranges and flags, data-quality
warnings, a **"what could make this analysis wrong"** section per stock, and the disclaimer.

---

## Development

```bash
python -m pytest            # 65 offline unit tests (no network)
python -m ruff check .      # lint
python -m warren.ui.theme   # regenerate .streamlit/config.toml from warren/ui/theme.py
```

Layout: `warren/data` (sources, cache, queue), `warren/metrics`, `warren/valuation`,
`warren/scoring`, `warren/llm`, `warren/reports`, `warren/backtest`, `warren/ui` (one `theme.py`
holds every color and font token), `warren/engine.py` (the shared pipeline), `warren/cli.py`, `app.py`.

`scripts/screenshots.py` is an optional helper that regenerates the README screenshots. It needs
Playwright and is not a dependency.

---

## Troubleshooting

- **`SSL: CERTIFICATE_VERIFY_FAILED` on Windows.** Antivirus "web shields" (AVG, Avast, and others)
  re-sign HTTPS traffic with their own root certificate. With `use_system_cert_store: true` (the
  default), Warren builds a CA bundle from certifi plus the Windows certificate store, so
  verification stays **on** and works. It has no effect on other operating systems.
- **"SEC_USER_AGENT_EMAIL is not set" warning.** Add your email to `.env`. SEC may throttle requests
  that have no contact information.
- **Yahoo errors or empty prices.** yfinance is unofficial and occasionally breaks or rate-limits.
  Warren uses cached prices, then FMP/Alpha Vantage if keys are present, and otherwise shows the
  price as missing. `pip install -U yfinance` usually fixes breakage.
- **Don't create a `warren.py` file in the project root.** It would shadow the `warren` package.

---

## Known limitations

- **Free data has gaps.** XBRL tagging varies by company; some metrics (for example interest expense
  or capex) can be missing or mis-tagged for a given filer. Missing values are shown as "—" and
  penalized rather than guessed. Spot-check anything important against the filings.
- **yfinance is unofficial** and can change without notice.
- **Owner earnings are approximate.** Maintenance capex is unknowable from filings; min(capex, D&A)
  is a convention, not a fact.
- **The DCF uses historical growth**, haircut and capped. It cannot see a business's future.
  Treat the intrinsic value as a range, not a target.
- **Sector comparisons** use only the loaded universe, and sector labels come from the S&P list or Yahoo.
- **Banks and insurers are excluded** by design; so are companies with fewer than 5 years of filings.
- **10-K excerpts are extracted heuristically** and truncated. Odd filings may yield "insufficient data".
- **The backtest has survivorship bias** (today's constituents), rebalances once a year on monthly
  dividend-adjusted prices, ignores costs and taxes, applies today's assumptions to the past, and
  uses only filings dated before each rebalance. It is a sanity check, not evidence of future returns.
- Quotes in the "Wisdom of the Day" banner are short, attributed, and sourced in `warren/ui/quotes.json`.
  The tagline is a paraphrase, not a quote.

---

*Warren is educational research software, not financial advice. It does not predict returns.
Do your own research and consider a licensed advisor before investing.*
