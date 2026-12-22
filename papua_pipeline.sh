#!/usr/bin/env bash
# Upload papua.logosid documents while the fetch stage is still running, then
# drain. Mirrors delpher_pipeline.sh: the uploader holds its own flock, so a
# second instance exits harmlessly instead of double-posting.
set -u
cd /home/xx/Documents/workspaces/pustaka-taratsa-scraper || exit 1
LOG=output/papua_logosid/pipeline.log
echo "$(date '+%F %T') pipeline start" >>"$LOG"

while pgrep -f 'fetch_papua_docs.py' >/dev/null; do
  .venv/bin/python upload_papua_docs.py >>output/papua_logosid/upload.log 2>&1
  echo "$(date '+%F %T') cycle done; fetch still running" >>"$LOG"
  sleep 240
done

echo "$(date '+%F %T') fetch finished; final drain" >>"$LOG"
.venv/bin/python upload_papua_docs.py >>output/papua_logosid/upload.log 2>&1
echo "$(date '+%F %T') pipeline finished" >>"$LOG"
