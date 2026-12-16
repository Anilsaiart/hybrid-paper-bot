"""Six shortlisted bots: signals, leg builders and parameters (1 lot each, Rs 50,000 virtual capital)."""
from math import sqrt
from hedgebot import rnd

cheap = lambda r: r.Vpct < 0.6        # option buying only when India VIX < 60th percentile of last year

# 1. Theta Collector: Nifty weekly iron condor, Wednesday entry, shorts at 1 expected move, 300-pt wings
def theta_sig(df, i): return 'IC' if df.index[i].weekday() == 2 else None
def theta_build(S, r, sig, step):
    em = S * r.V / 100 * sqrt(6 / 365); ks, kb = rnd(S + em, step), rnd(S - em, step)
    return [(-1, ks, 'C'), (1, ks + 300, 'C'), (-1, kb, 'P'), (1, kb - 300, 'P')]

# 2/3. Trend Riders: 20/50 EMA trend, fresh close beyond 20 EMA -> debit spread
def trend_sig(I):
    def f(df, i):
        if i < 1: return None
        r, p = df.iloc[i], df.iloc[i - 1]
        if r[I+'20'] > r[I+'50'] and r[I] > r[I+'20'] and not p[I] > p[I+'20']: return 'UP'
        if r[I+'20'] < r[I+'50'] and r[I] < r[I+'20'] and not p[I] < p[I+'20']: return 'DN'
    return f
def debit_build(width):
    def f(S, r, sig, step):
        k = rnd(S, step)
        return [(1, k, 'C'), (-1, k + width, 'C')] if sig == 'UP' else [(1, k, 'P'), (-1, k - width, 'P')]
    return f

# 4/6. Breakout Hunters: close beyond 5-day high/low with the 20/50 EMA trend, VIX cheap -> ATM Call/Put
def breakout_sig(I):
    def f(df, i):
        r = df.iloc[i]
        if not cheap(r): return None
        if r[I] > r[I+'5H'] and r[I+'20'] > r[I+'50']: return 'C'
        if r[I] < r[I+'5L'] and r[I+'20'] < r[I+'50']: return 'P'
    return f

# 5. Nifty Trend Pullback: in trend, day touches 20 EMA but closes on the trend side, VIX cheap -> ATM Call/Put
def pullback_sig(df, i):
    r = df.iloc[i]
    if not cheap(r): return None
    if r.N20 > r.N50 and r.NL <= r.N20 <= r.N and r.N > r.N50: return 'C'
    if r.N20 < r.N50 and r.NH >= r.N20 >= r.N and r.N < r.N50: return 'P'

NIFTY = dict(index='N', lot=65, step=50, slip=0.5, iv_mult=1.0)
BANK = dict(index='B', lot=30, step=100, slip=2.0, iv_mult=1.2)
# target / stop: spreads = multiple of entry credit/debit; buys = fraction of premium
BOTS = [
    dict(name='Theta Collector', kind='spread', **NIFTY, signal=theta_sig, build=theta_build, hold_days=5, expiry_days=6, target=0.5, stop=2.0),
    dict(name='Nifty Trend Rider', kind='spread', **NIFTY, signal=trend_sig('N'), build=debit_build(300), hold_days=10, expiry_days=14, target=1.0, stop=0.5),
    dict(name='BN Trend Rider', kind='spread', **BANK, signal=trend_sig('B'), build=debit_build(800), hold_days=10, expiry_days=27, target=1.0, stop=0.5),
    dict(name='Nifty Breakout Hunter', kind='buy', **NIFTY, signal=breakout_sig('N'), hold_days=10, expiry_days=40, target=1.5, stop=0.30),
    dict(name='Nifty Trend Pullback', kind='buy', **NIFTY, signal=pullback_sig, hold_days=10, expiry_days=27, target=1.5, stop=0.30),
    dict(name='BN Breakout Hunter', kind='buy', **BANK, signal=breakout_sig('B'), hold_days=5, expiry_days=40, target=0.8, stop=0.50),
]
