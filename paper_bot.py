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

# FIX (Anil 2026-12-18): per-bot "why no trade today" status, so a quiet bot is explained, not silent.
def signal_status(b, df):
    """Plain reason for today's signal check (last row = today's 3:30 PM close)."""
    r, p = df.iloc[-1], df.iloc[-2]
    name = b['name']; I = b['index']; ix = 'Nifty' if I == 'N' else 'BankNifty'
    sig = b['signal'](df, len(df) - 1)
    names = {'C': 'CALL buy', 'P': 'PUT buy', 'UP': 'bull debit spread', 'DN': 'bear debit spread', 'IC': 'iron condor'}
    if sig: return f"SIGNAL today: {names.get(sig, sig)}"
    if name == 'Theta Collector':
        return f"No signal: enters only on Wednesday (today {df.index[-1].strftime('%A')})"
    up = r[I+'20'] > r[I+'50']; trend = 'uptrend' if up else 'downtrend'
    if 'Trend Rider' in name:
        side_now = r[I] > r[I+'20'] if up else r[I] < r[I+'20']
        side_prev = p[I] > p[I+'20'] if up else p[I] < p[I+'20']
        if not side_now: return f"No signal: {trend}, but close {r[I]:,.0f} not beyond 20 EMA {r[I+'20']:,.0f}"
        if side_prev: return f"No signal: {trend}, close already beyond 20 EMA yesterday (needs a fresh cross)"
        return 'No signal'
    vix_ok = r.Vpct < 0.6
    if not vix_ok: return f"No signal: VIX filter blocked (VIX rank {r.Vpct*100:.0f}% of 1 yr, needs <60%)"
    if 'Breakout' in name:
        lvl = r[I+'5H'] if up else r[I+'5L']
        word = 'below 5-day high' if up else 'above 5-day low'
        return f"No signal: {trend}, VIX ok ({r.Vpct*100:.0f}%), close {r[I]:,.0f} {word} {lvl:,.0f}"
    if 'Pullback' in name:
        return f"No signal: {trend}, VIX ok, day did not touch 20 EMA {r[I+'20']:,.0f} with close on trend side"
    return 'No signal'

def rs(v): return f"Rs {v:,}" if v >= 0 else f"-Rs {abs(v):,}"

def main():
    load_dotenv()
    start = env('PAPER_START_DATE')                               # e.g. 2026-12-17
    if '--no-download' not in sys.argv: download()
    cfg = load_config(); capital = cfg['capital_per_bot']
    end = os.environ.get('REPORT_END_DATE')                       # optional: rebuild an old day's report
    df = load_market(end=end); last = df.index[-1].date()
    today = (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=5, minutes=30)).date()
    lines = [f'📊 Hybrid Paper Bots | {last} | Nifty {df.N.iloc[-1]:,.0f} | BankNifty {df.B.iloc[-1]:,.0f} | VIX {df.V.iloc[-1]:.2f}',
             f'Paper run since {start}. Rs {capital:,} virtual capital per bot, 1 lot each, Shoonya charges included.']
    if not end and last != today:                                 # FIX: say when Yahoo has not given today's close yet
        lines.append(f'⚠️ Data check: latest close in data is {last}, today is {today} (holiday or Yahoo delay).')
    else:
        lines.append(f'✅ Run OK: scheduler ran, data has the {last} close.')
    lines.append('')
    rows = []; total = 0; total_open = 0
    for b in BOTS:
        mode = cfg['bots'][b['name']]['exit_mode']
        t, op = (run_spread if b['kind'] == 'spread' else run_buy)(df, b, mode == 'hybrid_new', start)
        n = len(t)
        wins = int((t.net > 0).sum()) if n else 0; losses = n - wins
        gross = int(t.gross.sum()) if n else 0
        chg = int(t.charges.sum()) if n else 0
        slp = int(t.slippage.sum()) if n else 0
        net = int(t.net.sum()) if n else 0
        mtm = op['mtm'] if op else 0
        total += net; total_open += mtm
        rows.append((b['name'], n, wins, losses, gross, chg, net, mtm))
        lines.append(f"▪️ {b['name']} [{'hybrid' if mode == 'hybrid_new' else 'original'} exits]")
        lines.append(f"   Trades {n} | Win {wins} / Loss {losses}")
        lines.append(f"   Gross {rs(gross)} | Shoonya charges {rs(chg)} | Slippage {rs(slp)} | Net {rs(net)}")
        lines.append(f"   Capital {rs(capital + net)}")
        for k, (_, x) in enumerate(t.iterrows(), 1):
            lines += trade_lines(x, b['kind'], k)
            lines.append(f"      Gross {rs(int(x.gross))} - charges {rs(int(x.charges))} - slippage {rs(int(x.slippage))} = Net {rs(int(x.net))}")
            if x.exit == str(last): lines.append('      ✅ Closed today')
        if op:
            extra = f" | SL {op['stop']}" if 'stop' in op else ''
            entry_p = f"Rs {op['legs'].split('@ ')[-1]}" if b['kind'] == 'buy' else prem(op['prem_in'], 'spread')
            lines.append(f"   🔓 OPEN: {op['legs']}")
            lines.append(f"      Entry: {op['entry']} 3:30 PM close | {entry_p} | spot {op['spot_in']:,}{extra}")
            ltp = f" | LTP Rs {op['ltp']}" if 'ltp' in op else ''
            lines.append(f"      MTM {rs(mtm)}{ltp} | entry charges paid {rs(op['entry_charges'])} | MTM after charges {rs(mtm - op['entry_charges'])}")
            if op['entry'] == str(last):
                lines.append('   🆕 New entry today: bought at today\'s close, so MTM is Rs 0 today. First real MTM after the next trading day\'s close.')
        else:
            lines.append('   No open position')
        if op and op['entry'] != str(last): st = 'In trade, holding (new signals wait till this exits)'
        else: st = signal_status(b, df) + (' -> entered' if op else '')
        lines.append(f"   Status: {st}")
        lines.append('')
    lines += ['📋 Summary (Trades | W/L | Gross | Charges | Net | Open MTM)']
    for nm, n, w, l, g, c, ne, m in rows:
        lines.append(f"   {nm}: {n} | {w}/{l} | {rs(g)} | {rs(c)} | {rs(ne)} | {rs(m)}")
    lines += ['', f'💰 Total net realised {rs(total)} | Open MTM {rs(total_open)} | Combined {rs(total + total_open)}',
              'Net = Gross - Shoonya charges - slippage. Open MTM is before exit charges.',
              'Times: entries and most exits at the 3:30 PM close (daily data); option-buy Target/SL hits are intraday from the day high/low.',
              'Prices are modelled from India VIX (paper only). Not investment advice.']
    msg = '\n'.join(lines); print(msg); send_telegram(msg)

if __name__ == '__main__':
    main()
