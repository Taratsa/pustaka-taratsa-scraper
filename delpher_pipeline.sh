#!/bin/bash
# Drain Delpher downloads into uploads until the downloader finishes and no new files remain.
cd /home/xx/Documents/workspaces/pustaka-taratsa-scraper || exit 1
while true; do
  .venv/bin/python upload_delpher_issues.py >> output/langka_gerwani/delpher_upload_run.log 2>&1
  if ! pgrep -f 'download_delpher_issues.py' > /dev/null; then
    # one final drain after the downloader exits
    .venv/bin/python upload_delpher_issues.py >> output/langka_gerwani/delpher_upload_run.log 2>&1
    echo "$(date +%F' '%T) pipeline finished" >> output/langka_gerwani/delpher_upload_run.log
    break
  fi
  sleep 300
done
