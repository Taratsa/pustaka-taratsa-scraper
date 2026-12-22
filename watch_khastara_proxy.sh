#!/usr/bin/env bash
# Wait for the Khastara file proxy to recover, then start the newspaper download.
# One probe every INTERVAL seconds (default 20 min), up to MAX_HOURS. Uses the downloader's own probe.
set -u
cd /home/xx/Documents/workspaces/pustaka-taratsa-scraper
PY=.venv/bin/python
INTERVAL=${INTERVAL:-1200}
MAX_HOURS=${MAX_HOURS:-8}
end=$(( $(date +%s) + MAX_HOURS*3600 ))
while [ "$(date +%s)" -lt "$end" ]; do
  if $PY - <<'E'
import sys
sys.path.insert(0,'output/khastara_monograf/inputs')
import download_pdfs_polite as d
ok, dt, note = d.proxy_probe(d.pick_proxy_probe_url())
print(f"proxy {note} {dt:.2f}s", flush=True)
sys.exit(0 if ok else 1)
E
  then
    echo "$(date '+%F %T') proxy healthy -> starting pilot download"
    exec $PY download_khastara_news.py --matched --cats 424011 --start-wait 600 --start-interval 120 --pause 2 \
        >> output/langka_colonial/news_dl_pilot.log 2>&1
  fi
  echo "$(date '+%F %T') proxy still down; next probe in ${INTERVAL}s"
  sleep "$INTERVAL"
done
echo "$(date '+%F %T') gave up after ${MAX_HOURS}h"
