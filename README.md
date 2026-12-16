# Nifty / Bank Nifty Hybrid Paper-Trading Bots

Six options strategies on Nifty and Bank Nifty, each with Rs 50,000 virtual capital and 1 lot
(Nifty 65, Bank Nifty 30). **Paper trading only: no script places a real order.**

## What is inside

| File | Purpose |
|---|---|
| `hedgebot.py` | Core engine: data loading, indicators, option pricing, Shoonya charges, exit logic (original + hybrid) |
| `strategies.py` | The 6 bots: entry signals, legs, targets, stops, holding periods |
| `bot_config.json` | **Exit mode per bot** (`original` or `hybrid_new`), capital, lots |
| `backtest.py` | Backtest with the config (`--compare` = old vs new exits, `--refresh` = download fresh data) |
| `paper_bot.py` | Daily paper run + Telegram report |
| `chart.py` | Comparison chart from `results/compare_exit_rules.csv` |
| `data/` | Nifty, Bank Nifty, India VIX daily data (Yahoo Finance), Jan 2023 to 15 Dec 2026 |
| `results/` | Backtest results, all trades, comparison chart, sample Telegram report |
| `.env.example` | Environment variables template |

## The 6 bots and their exit mode

| Bot | Type | Exit mode |
|---|---|---|
| Theta Collector | Nifty weekly Iron Condor (Wed entry, shorts at 1 expected move, 300-pt wings) | original |
| Nifty Trend Rider | 20/50 EMA trend, 300-pt debit spread | **hybrid_new** |
| BN Trend Rider | 20/50 EMA trend, 800-pt debit spread | **hybrid_new** |
| Nifty Breakout Hunter | 5-day high/low breakout with trend, ATM Call/Put, VIX cheap | original |
| Nifty Trend Pullback | Pullback to 20 EMA in trend, ATM Call/Put, VIX cheap | original |
| BN Breakout Hunter | 5-day high/low breakout with trend, ATM Call/Put, VIX cheap | **hybrid_new** |

**Original exits:** target, stop-loss, max holding days, expiry. Option buys also move SL to +5% once premium is up 30%.

**Hybrid_new exits = original exits plus:**
1. **50% trail:** once open profit reaches 50% of target, SL locks +50% of target.
2. **Uncertainty exit:** after 50% is reached, exit fully if India VIX rises >5% in a day, or the index moves
   against the trade by >0.3x its 14-day average daily move (iron condor: any swing >0.8x). Logged as 50% / 60% / 70%+.
   With 1 lot, a partial exit is not possible, so every exit is full.

To switch a bot, change its `exit_mode` in `bot_config.json`. Nothing else needs editing.

## Backtest results (2 Jan 2023 to 15 Dec 2026, after Shoonya charges + slippage)

| Bot | Trades | Win % | Net P&L | Max DD |
|---|---|---|---|---|
| Theta Collector | 195 | 82.6 | Rs 1,59,375 | -32.0% |
| Nifty Trend Rider | 39 | 66.7 | Rs 94,683 | -26.0% |
| BN Trend Rider | 37 | 56.8 | Rs 68,882 | -20.6% |
| Nifty Breakout Hunter | 28 | 57.1 | Rs 1,09,179 | -43.6% |
| Nifty Trend Pullback | 29 | 48.3 | Rs 97,086 | -26.5% |
| BN Breakout Hunter | 34 | 55.9 | Rs 55,665 | -43.0% |
| **Total** | | | **Rs 5,84,870** | |

## Setup

Python 3.10+ on any always-on machine (laptop, VPS, or Raspberry Pi).

```bash
cd hybrid-bot
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # then fill TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, PAPER_START_DATE
python backtest.py                                       # should print TOTAL NET 584870
```

### Environment variables

| Variable | Needed | Meaning |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | yes | Token of a **new** bot from @BotFather |
| `TELEGRAM_CHAT_ID` | yes | Your chat id: send `/start` to the bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id` |
| `PAPER_START_DATE` | yes | First day of the paper month, `YYYY-MM-DD` |
| `BACKTEST_END` | no | Backtest end date (default 2026-12-15) |
| `SHOONYA_*` | no | Reserved for a future live phase. Not used in paper mode; leave empty |

### Daily run (after market close)

```bash
python paper_bot.py
```

Schedule it for 3:45 PM IST, Monday to Friday.

- **Linux / Mac (cron, server clock in IST):**
  `45 15 * * 1-5 cd /path/to/hybrid-bot && .venv/bin/python paper_bot.py >> paper.log 2>&1`
- **Windows:** Task Scheduler → Create Basic Task → Daily 3:45 PM → Program `.venv\Scripts\python.exe`, argument `paper_bot.py`, start in the `hybrid-bot` folder.

Holidays are handled automatically: no new candle means no new trades. See `results/sample_paper_report.txt` for what the Telegram message looks like.

### How the paper run works

Every run downloads fresh daily data and replays all 6 bots from `PAPER_START_DATE`. Because the rules are
fixed, the replay always gives the same trades, so there is no state file to corrupt. Entries and exits are
taken at the day's closing level; stop-losses and targets on option buys use the day's high and low.

## Important limits

- Option prices are **modelled** (Black-Scholes with India VIX), not real option-chain quotes. Real fills,
  premiums and liquidity will differ, most of all for the Iron Condor.
- End-of-day data only; intraday moves between closes are approximated.
- Some parameters were chosen after testing several settings, so the backtest may look better than reality.
  The 1-month paper run is the real test.
- Taxes are not deducted (F&O profit is business income at slab rate; confirm with a CA).
- Not investment advice. Keep live trading off until you decide otherwise.
