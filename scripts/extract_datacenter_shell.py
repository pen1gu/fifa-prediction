"""Extract official datacenter HTML shell for local mirroring."""
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parents[1] / "app" / "templates" / "datacenter" / "players_shell.html"
URL = "https://fconline.nexon.com/datacenter"


def main() -> None:
    html = httpx.get(URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=120.0).text
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT} ({len(html)} bytes)")


if __name__ == "__main__":
    main()
