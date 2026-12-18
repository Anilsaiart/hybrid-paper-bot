"""hedgebot: core engine for the Nifty / Bank Nifty hybrid paper-trading bots.

Option prices are synthetic (Black-Scholes with India VIX as implied volatility + simple skew),
because free historical option-chain data is not available. Charges follow Shoonya's Dec 2026 schedule.
"""
import json, os
from math import log, sqrt, exp
import numpy as np, pandas as pd
from scipy.stats import norm

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_START = '2023-01-01'          # indicators are computed from this date (keeps backtest + paper identical)
R = 0.065                          # risk-free rate for Black-Scholes
TICKERS = {'NSEI': '^NSEI', 'NSEBANK': '^NSEBANK', 'INDIAVIX': '^INDIAVIX'}

# ------------------------------------------------------------------ data
def _read(path):
    d = pd.read_csv(path, header=[0, 1], index_col=0, parse_dates=True)
    d.columns = [c[0] for c in d.columns]
    return d

def download(data_dir=os.path.join(HERE, 'data')):
    """Refresh the three CSVs from Yahoo Finance (needs internet)."""
    import yfinance as yf
    os.makedirs(data_dir, exist_ok=True)
    for name, tk in TICKERS.items():
        try:   # FIX: a Yahoo hiccup must not crash the daily run; keep the existing CSV instead
            d = yf.download(tk, start='2022-12-01', progress=False, auto_adjust=False, multi_level_index=True)
            if len(d) > 500: d.to_csv(os.path.join(data_dir, f'{name}.csv'))
        except Exception as e:
            print(f'[download {tk} failed, using saved data] {e}')

def load_market(data_dir=os.path.join(HERE, 'data'), end=None):
    n, b, v = (_read(os.path.join(data_dir, f'{k}.csv')) for k in TICKERS)
    df = pd.DataFrame({'N': n['Close'], 'NH': n['High'], 'NL': n['Low'],
                       'B': b['Close'], 'BH': b['High'], 'BL': b['Low'], 'V': v['Close']}).dropna()
    df = df[df.index >= DATA_START]
    if end: df = df[df.index <= end]
    ema = lambda s, k: s.ewm(span=k, adjust=False).mean()
    for I in 'NB':
        df[I + '20'] = ema(df[I], 20); df[I + '50'] = ema(df[I], 50); df[I + '200'] = ema(df[I], 200)
        df[I + '5H'] = df[I + 'H'].rolling(5).max().shift(1); df[I + '5L'] = df[I + 'L'].rolling(5).min().shift(1)
        df[I + 'chg'] = df[I].diff(); df[I + 'ATR'] = df[I + 'chg'].abs().rolling(14).mean().shift(1)
    df['Vpct'] = df.V.rolling(250, min_periods=120).rank(pct=True)
    df['Vday'] = df.V / df.V.shift(1) - 1
    return df

# ------------------------------------------------------------------ pricing & charges
def bs(S, K, T, iv, cp):
    T = max(T, 1e-5)
    d1 = (log(S / K) + (R + iv * iv / 2) * T) / (iv * sqrt(T)); d2 = d1 - iv * sqrt(T)
    if cp == 'C': return S * norm.cdf(d1) - K * exp(-R * T) * norm.cdf(d2)
    return K * exp(-R * T) * norm.cdf(-d2) - S * norm.cdf(-d1)

def iv_for(S, K, base, cp, mult=1.0):
    m = K / S - 1; iv = base * mult
    if cp == 'P' and m < 0: iv *= 1 + min(abs(m) * 4, 0.35)   # put skew
    if cp == 'C' and m > 0: iv *= 1 + min(m * 1.5, 0.15)
    return iv

def opt(S, K, days, vix, cp, mult):
    return bs(S, K, max(days, 0.2) / 365, iv_for(S, K, vix / 100, cp, mult), cp)

def order_charges(value, side):
    """Shoonya F&O option charges for one executed order (value = premium x qty)."""
    brok = 5.0; exch = value * 0.0003553; sebi = value * 10 / 1e7
    gst = 0.18 * (brok + exch + sebi)
    stt = value * 0.0015 if side == 'S' else 0.0
    stamp = value * 0.00003 if side == 'B' else 0.0
    return brok + exch + sebi + gst + stt + stamp

rnd = lambda x, s: round(x / s) * s

# ------------------------------------------------------------------ hybrid exit helpers
def uncertain(r, I, direction):
    """Market-uncertainty test used by the hybrid exit. direction +1 bull, -1 bear, 0 neutral."""
    move, atr = r[I + 'chg'], r[I + 'ATR']
    if r.Vday > 0.05: return True
    if direction == 0: return abs(move) > 0.8 * atr
    return direction * move < -0.3 * atr

def bucket(frac): return '70%+' if frac >= 0.7 else ('60%' if frac >= 0.6 else '50%')

# ------------------------------------------------------------------ engines
def run_spread(df, bot, hybrid, start=None):
    """Multi-leg spreads (iron condor / debit spreads). Exits checked on daily close."""
    I, lot, step, slip, mult = bot['index'], bot['lot'], bot['step'], bot['slip'], bot['iv_mult']
    hold, cal, tp, sl = bot['hold_days'], bot['expiry_days'], bot['target'], bot['stop']
    tr, pos = [], None
    for i, d in enumerate(df.index):
        r = df.iloc[i]; S = r[I]
        if pos:
            pos['held'] += 1; left = max(cal - (d - pos['d0']).days, 0)
            p1 = [bs(S, K, left / 365, iv_for(S, K, r.V / 100, cp, mult), cp) for (q, K, cp) in pos['legs']]
            pts = sum(q * p for (q, _, _), p in zip(pos['legs'], p1)) - pos['v0']
            T = tp * pos['ref']; why = None
            if pts >= T: why = 'Target'
            elif pts <= -sl * pos['ref']: why = 'SL'
            elif hybrid and pos['peak'] >= 0.5 * T and pts < 0.5 * T: why = 'Trail50'
            elif hybrid and pos['peak'] >= 0.5 * T and uncertain(r, I, pos['dir']): why = 'Unc ' + bucket(pts / T)
            elif pos['held'] >= hold or left == 0: why = 'Time'
            if hybrid and pts >= 0.5 * T: pos['peak'] = max(pos['peak'], pts)
            pos['mtm'] = pts * lot
            if why:
                ch = pos['ch'] + sum(order_charges(p * lot, 'S' if q > 0 else 'B') for (q, _, _), p in zip(pos['legs'], p1))
                sp = slip * len(pos['legs']) * 2 * lot
                tr.append({'bot': bot['name'], 'entry': d0(pos['d0']), 'exit': d0(d), 'legs': legstr(pos['legs']),
                           'spot_in': round(pos['S0']), 'spot_out': round(S),
                           'prem_in': round(pos['v0'], 1), 'prem_out': round(pos['v0'] + pts, 1),   # FIX: net premium in/out for the report
                           'why': why, 'gross': round(pts * lot),
                           'charges': round(ch), 'slippage': round(sp), 'net': round(pts * lot - ch - sp)})
                pos = None
        if pos is None and (i < len(df) - 1 or start is not None) and (start is None or d >= pd.Timestamp(start)):
            sig = bot['signal'](df, i)
            if sig:
                legs = bot['build'](S, r, sig, step)
                p0 = [bs(S, K, cal / 365, iv_for(S, K, r.V / 100, cp, mult), cp) for (q, K, cp) in legs]
                v0 = sum(q * p for (q, _, _), p in zip(legs, p0))
                ch = sum(order_charges(p * lot, 'B' if q > 0 else 'S') for (q, _, _), p in zip(legs, p0))
                pos = {'d0': d, 'legs': legs, 'v0': v0, 'ref': max(abs(v0), 1), 'held': 0, 'ch': ch, 'S0': S,
                       'peak': -1e9, 'dir': {'UP': 1, 'DN': -1}.get(sig, 0), 'mtm': 0.0}
    openp = None if pos is None else {'bot': bot['name'], 'entry': d0(pos['d0']), 'legs': legstr(pos['legs']),
                                      'spot_in': round(pos['S0']), 'prem_in': round(pos['v0'], 1), 'mtm': round(pos['mtm']),
                                      'entry_charges': round(pos['ch'])}   # FIX: entry-side Shoonya charges for the report
    return pd.DataFrame(tr), openp

def run_buy(df, bot, hybrid, start=None):
    """Single-leg ATM Call/Put buying. SL/target checked on the day's high/low (SL first = conservative)."""
    I, lot, step, slip, mult = bot['index'], bot['lot'], bot['step'], bot['slip'], bot['iv_mult']
    hold, cal, tp, sl = bot['hold_days'], bot['expiry_days'], bot['target'], bot['stop']
    H, L = I + 'H', I + 'L'; tr, pos = [], None
    for i, d in enumerate(df.index):
        r = df.iloc[i]
        if pos:
            pos['held'] += 1; left = cal - (d - pos['d0']).days; K, cp = pos['K'], pos['cp']
            fav, adv = (r[H], r[L]) if cp == 'C' else (r[L], r[H])
            best, worst = opt(fav, K, left, r.V, cp, mult), opt(adv, K, left, r.V, cp, mult)
            close = opt(r[I], K, left, r.V, cp, mult)
            p0 = pos['p0']; T = p0 * tp; half = p0 + 0.5 * T; exitp = None; why = ''
            if worst <= pos['stop']:
                exitp = pos['stop']
                why = 'Trail50' if hybrid and pos['stop'] >= half - 1e-9 else ('BE-trail' if pos['stop'] > p0 else 'SL')
            elif best >= p0 + T: exitp, why = p0 + T, 'Target'
            elif hybrid and pos['armed'] and close >= half and uncertain(r, I, 1 if cp == 'C' else -1):
                exitp, why = close, 'Unc ' + bucket((close - p0) / T)
            elif pos['held'] >= hold or left <= 1: exitp, why = close, 'Time'
            if exitp is None:
                if hybrid and best >= half: pos['stop'] = max(pos['stop'], half); pos['armed'] = True
                if close >= p0 * 1.3: pos['stop'] = max(pos['stop'], p0 * 1.05)   # original breakeven trail
                pos['mtm'] = (close - p0) * lot; pos['last'] = close
            else:
                ch = order_charges(p0 * lot, 'B') + order_charges(exitp * lot, 'S')
                sp = slip * 2 * lot
                tr.append({'bot': bot['name'], 'entry': d0(pos['d0']), 'exit': d0(d), 'legs': f"BUY {K}{'CE' if cp == 'C' else 'PE'}",
                           'spot_in': round(pos['S0']), 'spot_out': round(r[I]), 'prem_in': round(p0, 1), 'prem_out': round(exitp, 1),
                           'why': why, 'gross': round((exitp - p0) * lot), 'charges': round(ch), 'slippage': round(sp),
                           'net': round((exitp - p0) * lot - ch - sp)})
                pos = None
        if pos is None and (i < len(df) - 1 or start is not None) and (start is None or d >= pd.Timestamp(start)):
            sig = bot['signal'](df, i)
            if sig:
                S = r[I]; K = rnd(S, step); p0 = opt(S, K, cal, r.V, sig, mult)
                pos = {'d0': d, 'K': K, 'cp': sig, 'p0': p0, 'S0': S, 'held': 0, 'stop': p0 * (1 - sl),
                       'armed': False, 'mtm': 0.0, 'last': p0}
    openp = None if pos is None else {'bot': bot['name'], 'entry': d0(pos['d0']),
                                      'legs': f"BUY {pos['K']}{'CE' if pos['cp'] == 'C' else 'PE'} @ {pos['p0']:.1f}",
                                      'spot_in': round(pos['S0']), 'ltp': round(pos['last'], 1),
                                      'stop': round(pos['stop'], 1), 'mtm': round(pos['mtm']),
                                      'entry_charges': round(order_charges(pos['p0'] * lot, 'B'))}   # FIX: entry-side charges
    return pd.DataFrame(tr), openp

d0 = lambda d: str(pd.Timestamp(d).date())
def legstr(legs): return ' | '.join(f"{'S' if q < 0 else 'B'} {K}{'CE' if cp == 'C' else 'PE'}" for q, K, cp in legs)

def load_config(path=os.path.join(HERE, 'bot_config.json')):
    return json.load(open(path))

def stats(t, capital=50000):
    if not len(t): return {'trades': 0, 'win%': 0.0, 'net': 0, 'maxDD%': 0.0}
    eq = capital + t.net.cumsum()
    dd = min(((eq - eq.cummax()) / eq.cummax()).min(), (eq.min() - capital) / capital)
    return {'trades': len(t), 'win%': round(100 * (t.net > 0).mean(), 1), 'net': int(t.net.sum()), 'maxDD%': round(100 * dd, 1)}
