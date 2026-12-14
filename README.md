# Alpaca-Trader

A momentum trading robot on an Alpaca **paper** account. Every trade should trace
to a written rule, and the robot is judged against holding SPY. The trading
doctrine, the risk dials and the list of known defects live in `CLAUDE.md`.

## Safety

- **Paper only.** `config.py` refuses to start unless `ALPACA_BASE_URL` is
  `https://paper-api.alpaca.markets`.
- **Live on paper since 14 Dec 2026.** With `DRY_RUN = False` in `config.py` (the
  setting today) the robot sends its orders to the paper account. Set
  `DRY_RUN = True` to go back to a dry run: the robot still reads data, asks the
  advisors and logs every decision, but buys, sells, stops and closes are only
  logged as `[DRY RUN] Would …`.
- **Secrets** live in `.env.local`, which is never committed.
- `alpaca_momentum_bot.py` is the original bot, kept for reference. It ignores
  DRY_RUN: do not run it.

## Setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Create `.env.local` with:

```env
ALPACA_API_KEY=your_paper_key
ALPACA_SECRET_KEY=your_paper_secret
OPENAI_API_KEY=your_openai_key
NTFY_TOPIC=optional_topic_for_phone_alerts
```

Run it with `python3 main.py`. How to watch it is in `plan/monitoring.md`.

## What it does

**Before the open**
1. Builds a Form 4 briefing of insider purchases of $200K or more in S&P 500
   names (`summaries/form4-YYYY-MM-DD.md`).
2. Records closed trades from Alpaca's sell fills and builds a performance brief
   for the Head Advisor.

**Each cycle, every 50 minutes while the market is open** (skipped when Alpaca's clock says
it is closed)
1. **Holdings review**, before any buy. Each position is checked against the exit
   rules: sell one third at +10% and one third at +20%, then sell the rest after
   two closes below the 20-day average; sell a name whose trend broke on the next
   up-day close, or after 5 sessions; cut a name back to 15% per name.
   Exits are market orders.
2. **Pre-filter** on 15-minute bars: RSI above 55 and a rise of at least 0.5% over 5 bars.
   Form 4 names are added on the first cycle of the day.
3. **Buy rules**, in code, whatever the advisors say: daily close above the
   50-day average, 20-day above the 50-day and a 3-month return better than SPY;
   an average daily volume of at least 1,000,000 shares (20 sessions, SIP); VIX
   available; no new position 3 sessions before earnings.
4. **Advisors.** Momentum Analyst, Sentiment Analyst (VIX, SPY and sector trend,
   earnings date, headlines), Risk Manager and Portfolio Strategist each give an
   opinion; the Head Advisor decides. They can refuse or shrink a buy, never
   originate one that fails the buy rules.
5. **Sizing and the order.** A buy is sized on equity, never on buying power:
   see the dials below. It is a market order with a GTC stop attached.
6. **Stops.** Every position must have a live GTC stop; one is placed where it is
   missing.

**At the close** a daily summary (`summaries/YYYY-MM-DD.md`) leads with numbers,
each with its source and time: equity, today, since 12 May 2026 and since the
rules went live, each against SPY; every position with its P&L and distance to
its stop; today's trades with their rule. A short model comment follows.

## Risk dials (`config.py`)

| Dial | Value |
|---|---|
| New position | 7.5% of equity |
| Maximum per name | 15% per name |
| Maximum per sector | 40% per sector |
| Maximum positions | 10 positions |
| Cash floor, no margin | 5% cash |
| Hard stop | GTC at 2× the 14-day ATR, clamped to 5%–12% |
| Trims | one third at +10%, one third at +20% |
| Liquidity | 1,000,000 shares a day, 20-session average |
| Earnings | no new position 3 sessions before earnings |
| Universe | 31 tickers, plus Form 4 names |

Not in code yet (see `CLAUDE.md`): the VIX cash target, the don't-chase limits,
the one-add rule, the drawdown brake and the resilience screen.

## Models and cost

The advisors, Head Advisor and Form 4 analyst use `gpt-6.2-sol`; the daily
comment uses `gpt-6-luna`. Analysing one candidate takes five calls, about
$0.015. Most cycles find no candidate and cost nothing.

## Project structure

```
main.py                 Scheduler and cycle
config.py               Settings, risk dials, universe, paper-only check
market_data.py          Alpaca bars, account and positions
market_context.py       VIX, market and sector trend, earnings, headlines
trend.py                Daily trend filter
buy_rules.py            What must be true before a buy
sizing.py               Position size, or why a buy is refused
sectors.py              Sector of each ticker
holdings_review.py      Exit rules for every position
trade_executor.py       Orders, sells and GTC stops
performance_tracker.py  Closed trades from Alpaca fills
performance_brief.py    Track record for the Head Advisor
form4_fetcher.py        SEC Form 4 insider buys and the S&P 500 list
daily_summary.py        Numbers-first summary at the close
notifier.py             Phone alert after a buy (ntfy)
generate_dashboard.py   Writes dashboard.html from the trade logs
alpaca_momentum_bot.py  Original bot, reference only, ignores DRY_RUN
advisors/base.py                  Shared advisor call
advisors/momentum_analyst.py      Trend and entry timing
advisors/sentiment_analyst.py     Market and sector mood from real data
advisors/risk_manager.py          Portfolio risk
advisors/portfolio_strategist.py  Diversification
advisors/head_advisor.py          Final decision
advisors/form4_analyst.py         Pre-market insider briefing
tests/                  pytest suite; Alpaca and OpenAI are mocked
```

## Files it writes

`trading_bot.log` (everything), `trades.json` (orders sent),
`performance_log.json` (entries and exits), `summaries/` (daily summaries and
Form 4 briefings), plus small caches.

## Tests

```bash
venv/bin/python -m pytest -q tests
```
