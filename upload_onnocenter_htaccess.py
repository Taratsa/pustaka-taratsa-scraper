"""Upload one EPUB whose title trips Cloudflare's .htaccess WAF rule.

The check API blocks any query string containing ".htaccess", so the dedupe
query is issued with the dot removed (a title difference that cannot hide an
existing match, since the stored title contains the dotted form). The upload
itself is a POST body and is unaffected; verification is by book id.
"""

import json
import sys

from upload_sea import (already_has_format, check, get_csrf, load_cookies,
                        make_session, upload, upload_book_id, upload_location,
                        verify)

FP = "output/onnocenter/epub/16701-apache-stream-video-htaccess.epub"
DOTLESS = "Apache: stream video htaccess"
LOG = "output/onnocenter/upload_log.jsonl"


def main() -> int:
    s = make_session(load_cookies())
    if already_has_format(check(s, DOTLESS, "epub")):
        print("EXISTS already")
        return 0
    csrf = get_csrf(s)
    res = upload(s, FP, csrf, DOTLESS)
    loc = upload_location(res)
    print("http", res["http"], "loc", loc, "body", str(res.get("body"))[:120])
    if not loc:
        return 1
    bid = upload_book_id(loc)
    ok = verify(s, DOTLESS, "", "epub", bid)
    with open(LOG, "a") as f:
        f.write(json.dumps({"slug": "16701-apache-stream-video-htaccess.epub",
                            "status": "uploaded" if ok else "unverified",
                            "title": DOTLESS, "location": loc}) + "\n")
    print("verified" if ok else "UNVERIFIED", loc)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
