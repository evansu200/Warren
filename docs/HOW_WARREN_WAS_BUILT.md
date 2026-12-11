# How Warren Was Built

*A plain-English walkthrough for readers who have never written code.*

---

## 1. What Warren is, in one paragraph

Warren is a computer program that studies roughly 50 large U.S. companies (and optionally all
~500 in the S&P 500) the way the famous investors Warren Buffett and Charlie Munger say they study
businesses. It downloads each company's official financial reports, measures how good and how safe
each business is, estimates what the business might be worth, compares that to the current stock
price, and produces a **ranked list with a written explanation for every company**. You can use it
from a website that runs on your own computer, from text commands, or by chatting with it.

Two promises shaped every decision:

1. **It's free.** Only free data sources, no paid plans, no credit card sign-ups.
2. **It's honest.** It never invents numbers, never says "buy this," and never claims to predict
   whether a stock will go up. It's a research tool, not financial advice.

---

## 2. A few ideas you need first

### Investing ideas

| Term | What it means |
|---|---|
| **Stock price** | What the market charges *today* for one small slice (a "share") of a company. |
| **Intrinsic value** | An estimate of what that slice is *actually worth*, based on the cash the business should produce over its lifetime. Price is what you pay; value is what you get. |
| **Margin of safety** | How far the price sits *below* the estimated value. If a share is worth about $100 and costs $70, the margin of safety is 30%. Buffett's idea: buy with a cushion, because estimates can be wrong. |
| **Moat** | A lasting advantage (brand, network, low costs) that protects a business from competitors, like a moat around a castle. |
| **Return on invested capital (ROIC)** | For every $1 the company puts into its business, how many cents of profit come back each year. 25% is excellent; 5% is weak. |
| **Free cash flow (FCF)** | Cash left over after the company pays its bills and reinvests in equipment. It's the money that could actually go back to owners. |
| **Owner earnings** | Buffett's version of true profit: net income, plus accounting charges that aren't real cash (depreciation), minus the spending needed just to keep the business running. |
| **Debt ratios** | How much the company owes compared with what it earns. Too much debt makes a business fragile. |
| **P/E ratio** | Price ÷ earnings per share. A P/E of 20 means you pay $20 for every $1 of yearly profit. |

### Software ideas

| Term | What it means |
|---|---|
| **Code / program** | A precise list of instructions a computer follows. Warren is written in **Python**, a popular, readable programming language. |
| **API** | A "menu" a website offers to *programs* instead of people. Warren asks the SEC's API "give me Coca-Cola's reports" and gets back data instead of a web page. |
| **API key** | A password-like code some APIs require. Keys are secrets, so Warren keeps them in a private file called `.env` that is never uploaded or shown on screen. |
| **Cache** | A local storage spot for things already downloaded, so Warren doesn't re-download them every time. Warren's cache is a small database file (SQLite). |
| **Library / package** | Code someone else wrote that you can reuse. Warren uses libraries for charts, websites, math, and data downloads. |
| **Function** | A named, reusable mini-program inside the code, e.g. "calculate margin of safety." |
| **Test** | A small program that checks another part of the program gives the right answer. Warren has 65 tests. |
| **Git / GitHub** | Git records every version of the code, like "track changes" for a whole folder. GitHub is a website that stores those versions online. |

---

## 3. The big picture: how Warren works

Think of Warren as a factory with stations along an assembly line. Raw data comes in one end;
a ranked, explained list comes out the other.

```
 ┌───────────────┐   ┌──────────┐   ┌──────────────┐   ┌──────────┐   ┌──────────┐   ┌───────────────┐
 │ 1. Collect    │ → │ 2. Store │ → │ 3. Measure   │ → │ 4. Value │ → │ 5. Score │ → │ 6. Explain    │
 │ free data     │   │ (cache)  │   │ (metrics)    │   │ (DCF)    │   │ & rank   │   │ & show        │
 └───────────────┘   └──────────┘   └──────────────┘   └──────────┘   └──────────┘   └───────────────┘
   SEC, Yahoo,        SQLite file      ROIC, margins,    bear/base/     0-100 score,   website, chat,
   FRED                                debt, growth      bull values    filters        reports
```

The "engine" (`warren/engine.py`) runs that line from start to finish. The website, the text commands,
and the chat assistant all use the *same* engine, so they always agree with each other.

---

## 4. Station by station

### Station 1: Collecting free data (`warren/data/`)

| Source | What it provides | Cost |
|---|---|---|
| **SEC EDGAR** (the U.S. government's filing system) | About 10 years of official annual reports (10-Ks): revenue, profit, debt, cash, share counts, plus the written text of the report | Free; you only give an email so the SEC knows who's asking |
| **Yahoo Finance** (via the `yfinance` library) | Stock prices, price history, market size, trading volume | Free, no key |
| **FRED** (Federal Reserve Bank of St. Louis) | The 10-year Treasury interest rate and other economic data | Free |
| Finnhub, Financial Modeling Prep, Alpha Vantage | Optional backups for news and prices | Free tiers, only used if you add a key |

**Being polite to free services.** Free services limit how fast you can ask. The SEC allows 10
requests per second, so Warren caps itself at 8. Warren waits 1.5 seconds between Yahoo requests and
keeps a running count against each service's daily limit, saved so restarting the program can't
"forget" and overspend. If a request fails, Warren waits a little longer and retries; if it still
fails, it marks that company as incomplete and moves on instead of crashing.

**Double-checking.** Warren compares the SEC's revenue and profit figures with Yahoo's. If they
differ by more than 10%, it flags the company so you know to look closer.

### Station 2: Storing data (`warren/data/cache.py`)

Downloading 10 years of reports for 50 companies takes about 2 minutes, so Warren keeps a copy.
Each kind of data has a "freshness" timer: financial reports are kept for 7 days, prices for 1 day,
news for 12 hours. When a timer runs out, Warren downloads a fresh copy. If the download fails, it
keeps using the older copy and tells you.

### Station 3: Measuring each business (`warren/metrics/`)

Warren turns the raw numbers into about 30 measurements, grouped into questions Buffett would ask:

- **Is it a great business?** Returns on capital, profit margins, and how *stable* those margins are.
- **Is it financially strong?** Debt compared with earnings, ability to pay interest, cash on hand.
- **Does management use money well?** Are share counts shrinking (buybacks) or growing (dilution)?
  Did each dollar of profit kept in the business create at least a dollar of value (Buffett's "$1 test")?
- **Is the price sensible?** P/E and similar ratios compared with the company's own history and its industry.

### Station 4: Estimating value (`warren/valuation/dcf.py`)

This is the **discounted cash flow (DCF)** model, the standard way to estimate intrinsic value.

**The core idea: money later is worth less than money now.** $100 next year is worth less than
$100 today, because today's $100 could be invested and grow. A DCF:

1. Starts with the company's owner earnings (Warren uses a 3-year average to smooth out one lucky year).
2. Projects them forward: 5 years of growth, then 5 years slowing down, then slow growth forever.
3. "Discounts" each future year back to today's dollars using an interest rate (about 10%), never
   lower than the 10-year Treasury rate plus 4%.
4. Adds it all up, divides by the number of shares, and gets a value per share.

Because the future is uncertain, Warren runs **three scenarios**:

| Scenario | Growth assumption | Discount rate |
|---|---|---|
| Bear (pessimistic) | Half of past growth, capped at 6% | 11% |
| Base (middle) | Three-quarters of past growth, capped at 10% | 10% |
| Bull (optimistic) | Past growth, capped at 15% | 9% |

The result is a **range**, not a single "target price." Warren flags any scenario that depends on
aggressive assumptions. It also runs the math backward (a **reverse DCF**): "what growth rate
is today's price assuming?" That's often the most useful question.

### Station 5: Filtering, scoring, and ranking (`warren/scoring/`)

**Filters first.** Some companies are set aside into a "Too Hard Pile" (a Buffett phrase), each with
the reason written down: fewer than 5 years of data, repeatedly losing cash, too much debt, too small,
or a bank/insurer (whose financial statements don't fit these measurements).

**Then a score from 0 to 100**, built from four parts:

| Part | Weight |
|---|---|
| Business quality | 35% |
| Financial strength | 25% |
| Capital allocation (management) | 15% |
| Valuation (price vs. value) | 25% |

Each measurement has a "bad" level and a "good" level. A company gets 0 points at "bad," 100 at
"good," and proportional points in between. For example, if ROIC of 8% is "bad" and 20% is "good,"
then 14% earns 50 points. **Missing data earns only 25 points, never full marks**, so a company
can't look good just because a number is unavailable. All the weights and thresholds live in one
settings file (`config.yaml`), and the app's **Control Room** page lets you adjust them with sliders.

**Verdicts** put each company in a plain-language bucket, always shown as an icon plus words (never
color alone, for accessibility): 🏰 *Wide Moat, Fair Price*, 👑 *Wonderful, Not Cheap*,
🏯 *Fair Castle*, 🚬 *Cigar Butt* (cheap but mediocre), 🤔 *On the Fence*, 📥 *Too Hard Pile*.

### Station 6: Explaining and showing results

**The written case for each stock (`warren/scoring/thesis.py`).** You asked to know *why* a company
like Adobe ranks #1. For every ranked stock, Warren writes:

- **One-liner**, e.g. "32% ROIC, 87% gross margins, 17%/yr revenue growth; 38% below base-case value."
- **Why it ranks here**, including how it compares with the stocks just above and below it.
- **The case for owning it**: its strongest qualities, in plain sentences.
- **What the price implies**: the growth the market is betting on, from the reverse DCF.
- **What could make it wrong**: risks, weak spots, and warnings. One example: if profit margins
  are at a record high, a low P/E may be misleading, because earnings could fall back.
- **Bottom line**, which always ends: *"Educational research, not a recommendation."*

These are written by ordinary rules in the code, not by an AI, so every sentence is traceable to a number.

**The website (`app.py`, `warren/ui/`).** Built with **Streamlit**, a Python library that turns
code into an interactive web page. It runs on *your* computer at `http://localhost:8501`
("localhost" means "this machine"). Pages:

| Page | What you see |
|---|---|
| Dashboard | The ranked leaderboard, the "why" line, the case for each pick, the **Refresh live prices** button |
| Ask Warren | A chat assistant (see below) |
| Stock Deep Dive | Everything about one company: score breakdown, 10-year charts, valuation scenarios, flags |
| Screener | Filter all companies by any measurement |
| Compare | 2–4 companies side by side |
| Control Room | Sliders for weights and assumptions; data download progress; which keys are set (never the keys themselves) |
| Watchlist | Pin favorites and see when scores change |
| Time Machine | A historical test (with strong caveats) |
| About | Every rule, data source, and limitation |

It has a light "shareholder letter" theme and a dark theme.

**Reports (`warren/reports/`).** Each run can write a dated report document with all the assumptions,
the top picks, their cases, and a "what could make this analysis wrong" section for each.

**Text commands (`warren/cli.py`).** The same features from a terminal, e.g. `python -m warren run`.

---

## 5. The features added after the first version

### 5a. "Why is ADBE #1? Why should I buy it?"

Covered above (Station 6). Deliberately, Warren answers "why should I buy it?" with **the case for
and against**, never "buy." Telling someone to buy a specific stock is personalized financial
advice, and no data screen knows your goals, timeline, or risk tolerance.

### 5b. "Ask Warren": a chat assistant with real-time prices

**The challenge.** AI chatbots sometimes "hallucinate": they state numbers confidently that are
made up or out of date. For a stock tool, that's dangerous.

**The solution: tools.** Instead of letting the AI answer from memory, Warren gives it a toolbox of
nine data lookups (`warren/agent/tools.py`): get a live price, get a company's full analysis, get the
leaderboard, compare companies, get 10-year history, get news, read part of the annual report, get
economic data, explain the method. The AI is instructed to *use the tools first*, then answer
only from what they returned. This is called **tool calling**.

**Safety checks:**
- Every lookup is listed under the answer ("Data Warren looked up"), so you can verify it.
- Warren scans each answer for numbers that *don't* match the looked-up data and flags them.
- Prices show their exact trade time, plus a note that free quotes can be up to ~15 minutes delayed.

**Real-time prices.** When you ask about a stock, Warren fetches the latest 1-minute price from Yahoo,
then **re-prices** the analysis: margin of safety, P/E, and other price-based measurements are
recalculated at that live price. The estimated *value* doesn't change, because it comes from annual
reports, which don't change minute to minute.

**Three ways to run it, all free:**
1. **Gemini** (Google's AI), if you add a free key.
2. **Ollama**, an AI model running entirely on your own computer.
3. **Offline mode**, no AI at all: ordinary code recognizes common questions ("what's Coca-Cola worth?",
   "compare KO and PEP", "what could go wrong with it?") and answers straight from the data. This is
   what runs on this computer today, since no AI is installed and no Gemini key is set.

### 5c. The "Refresh live prices" button

On the dashboard, one click fetches current prices for all 52 companies in one batch (about 5
seconds), then re-scores and **re-ranks** the whole leaderboard at those prices. A status line shows
the price time and which stocks moved (e.g. "AMZN ▲1, ITW ▼1"), and ▲/▼ arrows appear next to
those stocks. "Use last close" switches back to the previous closing prices.

### 5d. Bigger prices

The price under each leaderboard row was made larger, bold, and darker so it's easy to read.

---

## 6. How the work was done: building, testing, fixing

The build followed a loop: **write a piece → run it → check the result → fix what's wrong → repeat.**

### Testing

There are **65 automated tests** (`tests/`). Each feeds the code a small, known example and checks
the answer. For instance: "given these cash flows, the DCF must return this value," or "if the
price rises 10%, margin of safety must shrink accordingly." Tests run in about 8 seconds without
internet. A tool called **ruff** also checks the code for mistakes and sloppy style.

The website was also checked visually. A helper script (`scripts/screenshots.py`) opens it in an
automated browser, clicks buttons, takes screenshots, and reports any errors on the page.

### Real problems found and fixed along the way

These are worth knowing because they show what building software actually looks like:

| Problem | Cause | Fix |
|---|---|---|
| Annual-report excerpts showed the table of contents instead of the real section | Section titles ("Item 1A. Risk Factors") appear several times in a report | Look only for titles at the start of a line and keep the longest matching section; added a test so it can't break again |
| Microsoft's section titles weren't found | Their file splits words into styled pieces ("R" + "ISK F" + "ACTORS") | Glue those pieces back together before searching |
| NVIDIA's very fast growth was described as "in line" | The growth wording had too few categories | Added more precise growth descriptions |
| A low P/E at record-high margins was called a bargain | At peak profits, earnings may fall back, which makes P/E look misleadingly cheap | Detect peak margins and warn instead of praising |
| Checking a live price made the app think new data had arrived and recompute everything | Live prices were counted as "new data" | Excluded live prices from that check |
| The main button's text became unreadable (dark on dark) when clicked | The style rule targeted the wrong part of the page | Targeted the button directly; verified in both themes |
| "8 rank changes" shown but no arrows visible | All moves were outside the top 10 being displayed | The status line now names the stocks that moved |
| The upload to GitHub would have skipped the data-download code | A rule meant to skip the local `data` folder also matched `warren/data` | Made the rule apply only to the top-level folder |

---

## 7. Security and honesty safeguards

- **No secrets in the code.** API keys live only in `.env`, which is excluded from GitHub. A template,
  `.env.example`, shows what to fill in with blank values. The app shows a key as only *set* or *missing*.
  Before uploading, the files were also scanned for anything that looks like a key.
- **No invented data.** Missing numbers show as "—" and are scored low, never guessed.
- **No predictions, no buy/sell calls.** Every page and report carries a disclaimer.
- **Transparency.** Every rule, weight, threshold, and data source is listed on the About page and in `config.yaml`.

---

## 8. Map of the files

```
Warren/
├── app.py                 Starts the website
├── config.yaml            Every adjustable number (weights, thresholds, assumptions)
├── .env.example           Template for your private keys (the real .env is never uploaded)
├── README.md              Technical instructions
├── warren/
│   ├── engine.py          The assembly line that ties everything together
│   ├── cli.py             Text commands (python -m warren ...)
│   ├── data/              Station 1-2: downloading, rate limits, cache
│   ├── metrics/           Station 3: measurements
│   ├── valuation/         Station 4: the DCF
│   ├── scoring/           Station 5-6: filters, score, verdicts, written cases
│   ├── agent/             The Ask Warren chat assistant and its tools
│   ├── llm/               Optional AI review of annual-report text
│   ├── reports/           Dated report documents
│   ├── backtest/          The historical "Time Machine" test
│   └── ui/                The website's pages, look, and charts
├── tests/                 65 automated checks
├── universes/             Lists of companies to analyze (50 default, S&P 500)
└── docs/                  Screenshots and this document
```

---

## 9. How to run it

1. Open a terminal in the Warren folder.
2. Type `python -m streamlit run app.py` and press Enter.
3. Open **http://localhost:8501** in a browser.
4. To stop it, press `Ctrl+C` in the terminal.

First-time setup on a new computer: install Python 3.11+, then run `pip install -e .`, copy
`.env.example` to `.env`, and put your email in `SEC_USER_AGENT_EMAIL`.

---

## 10. Honest limitations

- Free data has gaps; some companies tag numbers differently, so a measurement may be missing.
- Yahoo Finance's free feed is unofficial and can break or lag by ~15 minutes.
- "Maintenance spending" in owner earnings is an estimate; no report states it exactly.
- The DCF assumes the future resembles the past, haircut for caution. It can't foresee change.
- Banks and insurers are excluded.
- The historical test uses today's company list, which flatters results ("survivorship bias").

*Warren is educational research software, not financial advice. It does not predict returns.*
