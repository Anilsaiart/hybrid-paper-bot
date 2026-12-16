"""Daily paper-trading run for the 6 hybrid bots. Run once each trading day after 3:30 PM IST.
It downloads fresh end-of-day data, replays every bot from PAPER_START_DATE (deterministic, so no state
file can drift), and sends the report to Telegram. No real orders are ever placed."""
import os, sys, datetime as dt, pandas as pd, requests
from hedgebot import load_market, run_spread, run_buy, load_config, download
from strategies import BOTS

def env(k, default=None):
    v = os.environ.get(k, default)
    if v is None: sys.exit(f'Missing environment variable {k} (see .env.example)')
    return v

def load_dotenv(path='.env'):
    if os.path.exists(path):
        for line in open(path):
            if '=' in line and not line.strip().startswith('#'):
                k, v = line.strip().split('=', 1)
                v = v.split('#', 1)[0].strip()   # FIX: strip inline '# comment' (as in .env.example), else PAPER_START_DATE breaks
                if v: os.environ.setdefault(k.strip(), v)

def send_telegram(text):
    token, chat = os.environ.get('TELEGRAM_BOT_TOKEN'), os.environ.get('TELEGRAM_CHAT_ID')
    if not token or not chat:
        print('[telegram not configured, printing only]'); return
    chunks, cur = [], ''                                         # FIX: split on line breaks (Telegram limit 4096)
    for line in text.split('\n'):
        if len(cur) + len(line) + 1 > 3900: chunks.append(cur); cur = ''
        cur += line + '\n'
    if cur.strip(): chunks.append(cur)
    for c in chunks:
        requests.post(f'https://api.telegram.org/bot{token}/sendMessage',
                      json={'chat_id': chat, 'text': c}, timeout=30).raise_for_status()


# FIX (Anil 2026-12-16): full trade list with entry/exit time, price and reason.
# Data is end-of-day, so entries and close-based exits are at the 3:30 PM close; option-buy Target/SL fills
# are detected from the day's high/low, so their exact minute is unknown and is shown as "intraday".
def reason(why):
    if why == 'Target': return 'Target'
    if why == 'SL': return 'SL'
    if why == 'Trail50': return 'SL (trailed at +50% of target)'
    if why == 'BE-trail': return 'SL (breakeven trail +5%)'
    if why.startswith('Unc'): return 'Uncertainty (' + why[4:] + ' of target)'
    if why == 'Time': return 'Time/Expiry exit'
    return why

def prem(v, kind, side='in', v_in=None):
    """Premium per unit. Spreads: entry = net credit received / debit paid; exit = cost to close / value sold."""
    if kind == 'buy': return f'Rs {v:,.1f}'
    credit = (v_in if v_in is not None else v) < 0
    if side == 'in': return f"credit {abs(v):,.1f}" if credit else f"debit {abs(v):,.1f}"
    return f"bought back {abs(v):,.1f}" if credit else f"sold {abs(v):,.1f}"

def trade_lines(x, kind, n):
    intraday = kind == 'buy' and x.why in ('Target', 'SL', 'Trail50', 'BE-trail')
    ex_t = f"{x.exit} intraday (hit on day's high/low)" if intraday else f'{x.exit} 3:30 PM close'
    return [f"   #{n} {x.legs}",
            f"      Entry: {x.entry} 3:30 PM close | {prem(x.prem_in, kind)} | spot {x.spot_in:,}",
            f"      Exit:  {ex_t} | {prem(x.prem_out, kind, 'out', x.prem_in)} | spot {x.spot_out:,}",
            f"      Reason: {reason(x.why)} | Net Rs {x.net:,} (charges Rs {x.charges:,})"]

def main():
    load_dotenv()
    start = env('PAPER_START_DATE')                               # e.g. 2026-12-17
    if '--no-download' not in sys.argv: download()
    cfg = load_config(); capital = cfg['capital_per_bot']
    df = load_market(); last = df.index[-1].date()
    lines = [f'📊 Hybrid Paper Bots | {last} | Nifty {df.N.iloc[-1]:,.0f} | BankNifty {df.B.iloc[-1]:,.0f} | VIX {df.V.iloc[-1]:.2f}',
             f'Paper run since {start}. Rs {capital:,} virtual capital per bot, 1 lot each, Shoonya charges included.', '']
    total = 0; total_open = 0
    for b in BOTS:
        mode = cfg['bots'][b['name']]['exit_mode']
        t, op = (run_spread if b['kind'] == 'spread' else run_buy)(df, b, mode == 'hybrid_new', start)
        realised = int(t.net.sum()) if len(t) else 0; mtm = op['mtm'] if op else 0
        total += realised; total_open += mtm
        wins = int((t.net > 0).sum()) if len(t) else 0
        lines.append(f"▪️ {b['name']} [{'hybrid' if mode == 'hybrid_new' else 'original'} exits]")
        lines.append(f"   Closed {len(t)} (won {wins}) | Realised Rs {realised:,} | Capital Rs {capital + realised:,}")
        for n, (_, x) in enumerate(t.iterrows(), 1):
            lines += trade_lines(x, b['kind'], n)
            if x.exit == str(last): lines.append('      ✅ Closed today')
        if op:
            extra = f" | SL {op['stop']}" if 'stop' in op else ''
            entry_p = f"Rs {op['legs'].split('@ ')[-1]}" if b['kind'] == 'buy' else prem(op['prem_in'], 'spread')
            lines.append(f"   🔓 OPEN: {op['legs']}")
            lines.append(f"      Entry: {op['entry']} 3:30 PM close | {entry_p} | spot {op['spot_in']:,}{extra} | MTM Rs {op['mtm']:,}")
            if op['entry'] == str(last): lines.append('   🆕 New entry today')
        else:
            lines.append('   No open position')
    lines += ['', f'💰 Total realised Rs {total:,} | Open MTM Rs {total_open:,} | Combined Rs {total + total_open:,}',
              'Times: entries and most exits at the 3:30 PM close (daily data); option-buy Target/SL hits are intraday from the day high/low.',
              'Prices are modelled from India VIX (paper only). Not investment advice.']
    msg = '\n'.join(lines); print(msg); send_telegram(msg)

if __name__ == '__main__':
    main()
