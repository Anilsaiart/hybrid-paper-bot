"""Backtest all 6 bots with the exit mode set per bot in bot_config.json.
Usage:  python backtest.py            (hybrid config, data in ./data)
        python backtest.py --compare  (original vs hybrid-new for every bot + chart)
        python backtest.py --refresh  (download fresh data first)"""
import sys, os, pandas as pd
from hedgebot import load_market, run_spread, run_buy, stats, load_config, download, HERE
from strategies import BOTS

def run(bot, df, hybrid, start=None):
    return (run_spread if bot['kind'] == 'spread' else run_buy)(df, bot, hybrid, start)

if __name__ == '__main__':
    if '--refresh' in sys.argv: download()
    df = load_market(end=os.environ.get('BACKTEST_END', '2026-12-15'))
    cfg = load_config()['bots']; out = os.path.join(HERE, 'results'); os.makedirs(out, exist_ok=True)
    print(f'Data {df.index[0].date()} -> {df.index[-1].date()}')
    if '--compare' in sys.argv:
        rows = []
        for b in BOTS:
            for h in (False, True):
                t, _ = run(b, df, h); rows.append({'bot': b['name'], 'version': 'New' if h else 'Previous', **stats(t)})
        r = pd.DataFrame(rows); print(r.to_string()); r.to_csv(os.path.join(out, 'compare_exit_rules.csv'), index=False)
    else:
        rows, alltr = [], []
        for b in BOTS:
            mode = cfg[b['name']]['exit_mode']; t, _ = run(b, df, mode == 'hybrid_new')
            rows.append({'bot': b['name'], 'exit_mode': mode, **stats(t)}); alltr.append(t)
        r = pd.DataFrame(rows); print(r.to_string()); print('TOTAL NET', r.net.sum())
        r.to_csv(os.path.join(out, 'hybrid_results.csv'), index=False)
        pd.concat(alltr).to_csv(os.path.join(out, 'hybrid_trades.csv'), index=False)
