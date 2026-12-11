# Alpaca-Trader — CLAUDE.md

## What this is

A paper-trading robot on its own Alpaca paper account (keys in `.env.local`).
`main.py` loops every 50 minutes in market hours: momentum pre-filter on 15-minute
bars → 4 GPT-4o advisors → Head Advisor → bracket order. Pre-market it builds a
Form 4 insider briefing and a performance brief. At the close it writes a daily summary.

It is my sandbox for testing my investing process with **more risk than my real
portfolio**. The goal is not activity. The goal is a robot where every trade traces
to a written rule, and which beats holding SPY.

## Hard rules for working in this repo

- **Paper only.** `ALPACA_BASE_URL` stays `https://paper-api.alpaca.markets`. Add a
  startup assert. Never add a live-trading path.
- **Secrets.** Never print, log, copy or commit `.env.local`.
- **No orders while developing.** Add a `DRY_RUN` flag and keep it on. Tests mock
  Alpaca and OpenAI. Placing, cancelling or closing anything needs my explicit go-ahead
  in that message.
- **My real portfolio is separate.** No real holdings, amounts or account data go in
  this repo.
- **Surgical changes.** One fix per commit, with a `pytest` test. Don't refactor
  adjacent code. Don't change a risk dial without asking. Mention unrelated issues,
  don't fix them.
- **Out of scope unless I ask:** switching LLM provider (the Claude port in
  `docs/claude-trader-prompt.md` is a separate project), options, shorts, crypto.

## State of the robot

Read on 11 Dec 2026 from `trading_bot.log`, `trades.json` and `performance_log.json`.

| Fact | Value |
|---|---|
| Start | $100,000 on 12 May 2026 |
| Equity now | $89,959 (log, 11 Dec 10:02 ET), 9 of 10 slots used, no buying power |
| Equity peak | about $125K in June (log) |
| Cycles run | 542, of which 294 found zero candidates |
| Head Advisor decisions | 568 PASS, 21 BUY, 32 SELL |
| Orders executed | 20 buys, **0 sells** |
| Closed trades | 5 wins, 5 losses; average win +14.6%, average loss −7.3% |

The robot has been stuck since 10 Nov: full of positions, no cash, and unable to sell.

## Known defects — fix in this order

1. **Sells never execute.** `trade_executor.execute_trade` sends every order as a
   bracket with long-side stop and target. Alpaca rejects it for sells
   (`take_profit.limit_price must be < stop_loss.stop_price`, 13 times in the log).
   Exits need a plain sell of shares actually held, after cancelling that symbol's open legs.
2. **Stops and targets only live for one day.** The bracket uses `time_in_force: day`,
   so both legs cancel at the close. After day one a position has no stop. Evidence:
   INTC bought with a 2% stop closed at −25.1%; ADP with a 5% target closed at +31.1%.
   Use GTC, and reconcile every cycle: each position must have a live protective order.
3. **Sizing is not what the config says.** "7.5% risk" with a 2% stop is 375% of buying
   power, so the binding cap is always 40% of equity per position, on margin. On day one
   the robot bought 5 positions of about $40K each on $100K of equity. Replace with the
   dials below, sized on equity and cash, not `buying_power`.
4. **Holdings are never reviewed.** The loop only analyses names that pass the *buy*
   filter. A held stock is looked at only when it is strong, so the robot proposes
   selling strength (AMD at RSI 90) and never reviews weakness. Add a holdings review pass.
5. **The Head Advisor buys without momentum.** 6 of the last 12 buys were made
   despite neutral or weak momentum, on diversification or an insider buy (AON, UBER, TSN, LEN,
   ACN, TFC). Momentum must be a required condition, in code, not in the prompt.
6. **The Sentiment Analyst has no data.** It infers macro mood from five 15-minute
   closes. Give it real inputs (VIX, SPY and sector-ETF trend, earnings date, headlines)
   or remove it.
7. **Only two days of price history.** 50 bars of 15 minutes cannot show a trend. Add
   daily bars for the 20/50-day averages and relative strength against SPY.
8. **Cycle crashes.** `object of type 'NoneType' has no len()` killed 25 cycles: `bars`
   comes back null. One bad symbol must not stop the cycle.
9. **Volume filter.** `MIN_VOLUME` compares 1M shares with the average of five
   15-minute bars, not daily volume. Check which feed the bars use and filter on daily
   volume from the delayed SIP feed.
10. **Form 4 names have no sector.** Force-added tickers outside `SECTOR_MAP` are
    "Unknown", which defeats the sector caps.
11. **Reporting.** The daily summary prints "Gain since April 13, 2026: +869.77%" and is
    prose with no numbers. `sync_closed_trades` pairs sell fills to entries by position
    in a list. The README and `plan/monitoring.md` are stale.

Defects 1 to 3 come first. Nothing else matters while the robot cannot exit and has no stops.

## Trading doctrine

These come from my real investing. The robot follows them in code. The advisors'
prompts repeat them, but a prompt is never the only enforcement.

**What gets bought**
- Cheap is not enough. A buy needs momentum, a strong sector, and a reason.
- Momentum is required: daily close above the 50-day average, 20-day above 50-day,
  and 3-month return better than SPY. Advisors can veto or cut size. They cannot
  originate a buy that fails this.
- Insider buys and diversification are size modifiers, never the thesis.
- Resilience screen: when SPY is below its 50-day average, rank candidates by their
  return on the last 10 SPY down days. Buy what held up, not what fell most.
- Count the factor, not the tickers. Correlated names (semis, AI suppliers) share one cap.

**When it gets bought**
- Don't chase parabolic moves. No buy if price is more than 8% above the 20-day average,
  daily RSI is above 80, or the stock is up more than 15% in 5 sessions. Wait for a pullback.
- No new position within 3 sessions before that company's earnings.
- Don't average down on broken momentum. Add only to a position that is above its
  entry and still passes the trend filter. One add per position.
- Cash is a position. VIX sets the cash target (table below). The target is a limit on
  exposure, not a buy signal. A buy still needs a setup.
- The failure I want to avoid: being right about a drop and then not deploying. When
  VIX is 21 or higher and a name passes the resilience screen, the robot buys.

**How it exits**
- Trims, not all-or-nothing: sell one third at +10%, one third at +20%, and hold the
  rest while price stays above the 20-day average (two closes below → sell).
- Sell broken names into bounces, not into lows. When a holding fails the trend filter
  but its stop has not hit, sell on the next up-day close, or after 5 sessions at the latest.
- A hard stop exists for the case nobody is watching. It is wide and it is always live.
- Make the order match the conviction: entries use a limit near the ask, decided
  exits use a market order.
- A valuation downgrade is not a thesis break. News that doesn't become revenue is not a thesis.

**Data honesty**
- Every number in logs and summaries carries its source and time.
- IEX gives price only. Volume, ranges and averages come from the delayed SIP feed.
- VIX never comes from Alpaca and is never proxied. Pick one source, log it. If VIX is
  unavailable, no new buys that cycle.

## Risk dials

The robot runs hotter than my real book, inside fixed limits. These live in `config.py`.

| Dial | My real book | Robot |
|---|---|---|
| Minimum cash | 10% | 5% |
| Margin | none | none (sum of positions ≤ equity) |
| Starter position | 0.5–5% | 7.5% of equity |
| Maximum per name | 10% | 15% (starter plus one add) |
| Maximum per sector or factor | judgment | 40% |
| Maximum positions | about 20 | 10 |
| Entry style | limits on pullbacks | may buy breakouts inside the don't-chase limits |
| Hard stop | none, thesis only | GTC at 2× the 14-day ATR, clamped to 5–12% |
| Drawdown brake | none | at −15% from equity peak: starters only, no adds |

VIX cash target for the robot (my table minus 10 points, floored at 5%). Bands are
lower-inclusive.

| VIX | Cash target |
|---|---|
| below 12 | 30–40% |
| 12–15 | 20–30% |
| 15–18 | 10–15% |
| 18–21 | 5–10% |
| 21 and above | 5% |

## Every trade is logged with

Rule that triggered it, one-line thesis, the checkable condition that would invalidate
it, stop and trim levels, advisor votes, and data source with timestamps.

## How the robot is judged

- Against SPY buy-and-hold since 12 May 2026, and separately since the date the new
  rules went live.
- By setup: win rate, average win, average loss, for trend buys, resilience buys and
  Form 4-assisted buys.
- Rule violations per week. The target is zero.
- The daily summary leads with numbers: equity, day P&L, P&L against SPY, each
  position with its P&L and distance to its stop. Then a short comment.

## Rollout

Fix defects 1 to 3 with `DRY_RUN` on. Then run the holdings review on the current
positions and show me the list of what the new rules would sell and why. Nothing is
sold until I say so.
