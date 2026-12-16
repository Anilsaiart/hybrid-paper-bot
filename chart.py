"""Draw results/compare_exit_rules.png from results/compare_exit_rules.csv (run backtest.py --compare first)."""
import pandas as pd, numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
r = pd.read_csv('results/compare_exit_rules.csv'); bots = list(dict.fromkeys(r.bot))
P = r[r.version == 'Previous'].set_index('bot').loc[bots]; N = r[r.version == 'New'].set_index('bot').loc[bots]
x = np.arange(len(bots)); w = 0.38; fig, ax = plt.subplots(2, 2, figsize=(14, 9))
for a, (c, t) in zip(ax.flat, [('net', 'Net P&L (Rs)'), ('win%', 'Win Rate %'), ('maxDD%', 'Max Drawdown %'), ('trades', 'Total Trades')]):
    a.bar(x - w/2, P[c], w, label='Previous', color='#9aa5b1'); a.bar(x + w/2, N[c], w, label='New exits', color='#1f6feb')
    a.set_title(t, weight='bold'); a.set_xticks(x); a.set_xticklabels([b.replace(' ', '\n', 1) for b in bots], fontsize=8); a.axhline(0, color='k', lw=.6)
ax[0, 0].legend(); plt.tight_layout(); plt.savefig('results/compare_exit_rules.png', dpi=130)
