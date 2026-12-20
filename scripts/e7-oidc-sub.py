"""E7-3 part 2a (release.yml's package job): print the `sub` claim of this job's OIDC token, and nothing else.

    python -I scripts/e7-oidc-sub.py
    python -I scripts/e7-oidc-sub.py --self-test

Requests a token for the audience api://AzureADTokenExchange from ACTIONS_ID_TOKEN_REQUEST_URL with
ACTIONS_ID_TOKEN_REQUEST_TOKEN (both set by the runner in a job with `id-token: write`), decodes the payload without
verifying it, and prints `sub: <claim>`. The token is never printed and no other claim is read out; a failure prints
its kind only. The federated credential of an Entra app registration is written from this claim (docs/notes/e7-design.md
section 2). The standard library only.
"""

import base64
import json
import os
import sys
import urllib.parse
import urllib.request

AUDIENCE = "api://AzureADTokenExchange"


def sub_of(token):
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))["sub"]


def main(argv):
    if argv == ["--self-test"]:
        return self_test()
    url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    bearer = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not bearer:
        print("e7-oidc-sub: no token request variables (is `id-token: write` set?)", file=sys.stderr)
        return 1
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(f"{url}{sep}audience={urllib.parse.quote(AUDIENCE, safe='')}",
                                 headers={"Authorization": f"bearer {bearer}", "User-Agent": "litepack-release-ci"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            token = json.load(r)["value"]
        print(f"sub: {sub_of(token)}")
    except Exception as e:  # never print the message: it could carry the URL
        print(f"e7-oidc-sub: failed ({type(e).__name__})", file=sys.stderr)
        return 1
    return 0


def self_test():
    def enc(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")

    tok = f"{enc({'alg': 'none'})}.{enc({'sub': 'repo:o/r:environment:x', 'other': 'secret'})}.sig"
    ok = sub_of(tok) == "repo:o/r:environment:x"
    print(f"{'ok' if ok else 'FAIL'}: the sub claim is read")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
