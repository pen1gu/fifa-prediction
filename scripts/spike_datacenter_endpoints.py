"""One-off spike: list datacenter AJAX paths embedded in the official page."""
import re
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    html = httpx.get(
        "https://fconline.nexon.com/datacenter",
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=60.0,
    ).text
    rel = sorted(set(re.findall(r'["\'](/datacenter/[A-Za-z0-9_]+)["\']', html)))
    print("RELATIVE_ENDPOINTS")
    for u in rel:
        print(u)

    print("\nPlayerList mentions", html.count("PlayerList"))
    idx = html.find("PlayerList")
    while idx >= 0 and idx < len(html):
        snippet = html[max(0, idx - 80) : idx + 120]
        if "url" in snippet.lower() or "ajax" in snippet.lower() or "post" in snippet.lower():
            print("---")
            print(snippet.replace("\n", " "))
        idx = html.find("PlayerList", idx + 1)
        if html.count("PlayerList") > 50:
            break

    scripts = re.findall(r'<script[^>]+src="([^"]+)"', html)
    print("\nSCRIPT_SRC count", len(scripts))
    for s in scripts:
        if "data" in s.lower() or "center" in s.lower() or "fc" in s.lower():
            print(s)

    dc_idx = html.find("var DataCenter")
    print("\nvar DataCenter at", dc_idx)
    if dc_idx >= 0:
        print(html[dc_idx : dc_idx + 2000])

    for needle in ("DataCenter =", "DataCenter=", "GetPlayerList:"):
        i = html.find(needle)
        print(needle, i)
        if i >= 0:
            print(html[i : i + 800][:800])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
