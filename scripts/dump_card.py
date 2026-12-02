import httpx
from bs4 import BeautifulSoup

t = httpx.post(
    "https://fconline.nexon.com/datacenter/PlayerList",
    data={"strPlayerName": "손흥민", "n1Strong": "1", "n4PageNo": "1"},
    headers={
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://fconline.nexon.com/datacenter",
        "X-Requested-With": "XMLHttpRequest",
    },
    timeout=60.0,
).text
u = BeautifulSoup(t, "html.parser").select_one("div[id^=area_playerunit_]")
for sel in [".td.default", ".td.pay", ".td.price", ".player_price", "td"]:
    nodes = u.select(sel)
    if nodes:
        print("===", sel, "===")
        print(nodes[0].prettify()[:2000] if nodes else "")
print("FULL len", len(u.prettify()))
print(u.prettify()[-2500:])
