#!/usr/bin/env python3
"""Preview only: run the normal collector with HOOKIT and Quadra added, writing site/data/preview.json
(shown by the hidden site/preview.html). Never touches latest.json."""
import json, os, shutil, tempfile
import collect

D = os.path.join(collect.ROOT, 'site', 'data')
cfg = json.load(open(collect.CONFIG))
cfg['platforms'] += json.load(open(os.path.join(collect.ROOT, 'collector', 'platforms_preview_extra.json')))['platforms']
tmp = os.path.join(tempfile.mkdtemp(), 'platforms.json')
json.dump(cfg, open(tmp, 'w'))
mcap = os.path.join(D, 'preview_mcap.json')
hist = json.load(open(mcap)) if os.path.exists(mcap) else {}
hist.update(json.load(open(collect.MCAP_FILE)))          # live pads: reuse what the live run just saved
json.dump(hist, open(mcap, 'w'), separators=(',', ':'))
coins = os.path.join(D, 'preview_coins.json')
shutil.copyfile(collect.COIN_FILE, coins)                # top coins: reuse the live run's lists (nothing is due again)
collect.CONFIG, collect.OUT, collect.MCAP_FILE, collect.COIN_FILE = tmp, os.path.join(D, 'preview.json'), mcap, coins
collect.main()
