# Launchpad scorecard

A neutral, hourly-updated comparison of token launchpads: revenue against market cap, with history and independent data checks.

- **Scorecard** (`index.html`): per-pad cards, ranked bars, trend charts (daily revenue, 7-day revenue, market cap, market cap ÷ yearly revenue; 30D / 90D / All; log scale), a week-by-week table, and the data checks.
- **Post graphics** (`graphics.html`): the four ready-to-post images for Etchy, StonkFun, PONS and Montra, each downloadable as a 2x PNG.

A GitHub Action runs every hour at :07 UTC. It fetches the data, runs the checks, commits `site/data/*.json`, and redeploys GitHub Pages.

## Definitions

- **Revenue:** each launchpad's own share of trading and launch fees, measured when the fees land, before buybacks and burns. Payouts to token creators and holder rewards are excluded.
- **7-day window:** the last 7 complete UTC days that *every* source has reported, so all pads always cover the same days.
- **Market cap:** CoinGecko's circulating market cap. History uses daily closes at 00:00 UTC.
- **Mcap / yearly revenue:** market cap ÷ (7-day revenue × 52).

## Sources and checks

| Pad | Revenue source | Independent check |
|---|---|---|
| Etchy | etchy.fun revenue API (`revenueUsd`, Etchy's own share) | The daily rows must add up to the all-time total. No third party covers Etchy. |
| StonkFun | DefiLlama `stonkfun` dailyRevenue (net of creator and reward payouts) | DefiLlama gross fees vs stonkfun.xyz "Total revenue". |
| PONS | ponsfamily.com analytics (protocol revenue) | DefiLlama `pons-v1` + `pons-v2` + `pons-v3` revenue, within 10%. |
| Montra | DefiLlama `montra` dailyRevenue | Revenue must never exceed fees. Montra's own API has no USD values. |
| All | CoinGecko market cap | CoinGecko price vs the liquidity-weighted DexScreener price, within 5%. For STONK only, CoinGecko supply vs 1B minus the burns StonkFun reports. |

The site also flags isolated one-day spikes and any source that couldn't be reached. An unreachable source keeps its last good data and is marked stale on the page.

## Adding a launchpad

1. Find its revenue on DefiLlama (defillama.com/fees) and note the slug or slugs.
2. Add an entry to `collector/platforms.json`:
   ```json
   {"id": "bonkfun", "name": "BONK.fun", "ticker": "BONK", "chain": "Solana", "color": "#EAB308",
    "revenue": {"type": "defillama", "slugs": ["bonk.fun-launchpad"], "label": "Protocol revenue", "site": "DefiLlama (bonk.fun-launchpad)"},
    "crosscheck": {"type": "llama_revenue_le_fees"},
    "historyComplete": true,
    "coingecko": "<coingecko id>",
    "contract": {"chain": "solana", "address": "<token mint>"}}
   ```
   Note: the `llama_revenue_le_fees` check currently uses the first slug only.
3. Add `site/assets/logo_<id>.png`, square, about 88 px or larger.
4. Check the pad's revenue definition on DefiLlama. It should be the platform's own share, like the others. Then push.

## Optional: CoinGecko API key

The free public CoinGecko API works, but it is rate-limited and shared. For more reliable history, create a free Demo key at coingecko.com/en/api. Add it under **Settings → Secrets and variables → Actions** as `COINGECKO_API_KEY`.

## Privacy

Keys live only in GitHub's encrypted Actions secrets, never in the repo. Before every data commit, `collector/privacy_check.py` scans every tracked file and data file for secret values, key and token formats, and email addresses (GitHub no-reply addresses are allowed). If it finds anything, the run stops before committing. You can run it locally the same way.

## Tests

`python collector/test_collect.py` runs offline before every fetch. It replays the Dec 8–14 figures and covers outages, lagging sources, disagreements and spikes.
