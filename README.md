# Launchpad revenue tracker

A static site that refreshes every hour and renders four graphics: revenue vs valuation, daily revenue for all four pads, revenue per $1M of market cap, and Etchy daily revenue. It covers Etchy, StonkFun, PONS and Montra. Each graphic downloads as a 2x PNG, and a "Key figures" block gives the numbers as copyable text.

## Setup (about 5 minutes)

1. Create a new GitHub repository. It can be private if your plan includes Pages for private repos; otherwise make it public.
2. Upload the contents of this folder to the repository's `main` branch, including the hidden `.github` folder. You can drag the files into GitHub's web uploader, or use:
   ```
   git init && git add . && git commit -m "init"
   git branch -M main
   git remote add origin https://github.com/<you>/<repo>.git
   git push -u origin main
   ```
3. In the repository, go to **Settings → Pages → Build and deployment → Source** and choose **GitHub Actions**.
4. Go to **Actions → Update data and deploy → Run workflow**. It takes about a minute. The site will be at `https://<you>.github.io/<repo>/`.

After that it runs on its own every hour at :07 UTC. The page also reloads its data every 10 minutes while it's open.

## What each number is

- **Window:** the last 7 complete UTC days that every source has reported. If one source hasn't posted yesterday yet, the window waits a day rather than mixing periods.
- **Fee revenue:** each platform's own share of trading fees, before buybacks and burns, counted when fees are claimed.
  - **Etchy:** `api.etchy.fun/api/etchy-token/revenue`, field `revenueUsd`.
  - **StonkFun:** `stonkfun.xyz/api/v2/revenue/daily`, `revenueUsd + stonkQuoteRevenueUsd`. This matches the "Total revenue" column on their site.
  - **PONS:** protocol `revenueUsd` from the series embedded in `ponsfamily.com/analytics`.
  - **Montra:** DefiLlama `summary/fees/montra?dataType=dailyRevenue`.
- **Market cap:** CoinGecko circulating market cap. Token ids: `etchy`, `stonk-3`, `pons`, `montra`.
- **Multiple:** market cap ÷ (7-day revenue × 52).
- **Week over week:** the 7-day window vs the 7 days before it.
- **"Record" wording:** only appears when the latest day is Etchy's highest day in its full history.

Sources can revise recent days, especially when they revalue claimed fees, so a past week can shift by a fraction of a percent.

## If a source fails

The run keeps that source's last good data and the site shows a red warning naming the source, so check those figures before posting. If a source is down on the very first run, that run fails; rerun it later.

## Files

- `collector/collect.py`: fetches the data and writes `site/data/latest.json`. It uses only the Python standard library.
- `collector/test_collect.py`: an offline test that reproduces the posted Dec 8–14 numbers. It runs before every fetch.
- `site/`: the page (`index.html`, `app.js`), logos, fonts, and the html-to-image library (MIT) used for PNG export.

## Notes

- GitHub can pause scheduled workflows in repositories with no activity for 60 days. The hourly data commits normally count as activity. If the schedule does stop, re-enable it under **Actions**.
- The data endpoints are public but unofficial. If a site changes its API, that source goes stale, and the warning tells you which one.
