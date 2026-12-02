import httpx

URL = "https://fconline.nexon.com/Scripts/datacenter/datacenter.js?202610142025"


def main():
    t = httpx.get(URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=60.0).text
    i = t.find("GetPlayerList: function")
    print(t[i : i + 2500])
    i2 = t.find("SetPlayerFavorit: function")
    print("\n\n=== SetPlayerFavorit ===")
    print(t[i2 : i2 + 1200])


if __name__ == "__main__":
    main()
