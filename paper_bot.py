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
    for i in range(0, len(text), 3900):                          # Telegram limit 4096 chars
        requests.post(f'https://api.telegram.org/bot{token}/sendMessage',
                      json={'chat_id': chat, 'text': text[i:i + 3900]}, timeout=30).raise_for_status()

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
        today = t[t.exit == str(last)] if len(t) else t
        for _, x in today.iterrows():
            lines.append(f"   ✅ Exit today: {x.legs} | {x.why} | Net Rs {x.net:,}")
        if op:
            extra = f" | SL {op['stop']}" if 'stop' in op else ''
            lines.append(f"   🔓 Open since {op['entry']}: {op['legs']}{extra} | MTM Rs {op['mtm']:,}")
            if op['entry'] == str(last): lines.append('   🆕 New entry today')
        else:
            lines.append('   No open position')
    lines += ['', f'💰 Total realised Rs {total:,} | Open MTM Rs {total_open:,} | Combined Rs {total + total_open:,}',
              'Prices are modelled from India VIX (paper only). Not investment advice.']
    msg = '\n'.join(lines); print(msg); send_telegram(msg)

if __name__ == '__main__':
    main()
