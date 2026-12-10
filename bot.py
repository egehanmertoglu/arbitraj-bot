"""BTC/USDT arbitraj PAPER bot. Gerçek emir YOK: sadece herkese açık fiyat okur, API anahtarı kullanmaz.
Başlat: python3 bot.py        Durdur: Ctrl+C        Süreli: python3 bot.py 10  (10 dakika)
Test:   python3 bot.py test
"""
import csv, json, ssl, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

KLASOR = Path(__file__).parent
AYAR = json.loads((KLASOR / "ayarlar.json").read_text())
CSV = KLASOR / "kayit.csv"
SSL = ssl.create_default_context(cafile="/etc/ssl/cert.pem")  # python.org Python'u macOS sertifikalarını kendisi bulamıyor

# Her borsa: (adres, json -> (alış teklifi bid, satış teklifi ask))
KAYNAK = {
    "binance": ("https://api.binance.com/api/v3/ticker/bookTicker?symbol=BTCUSDT",
                lambda j: (j["bidPrice"], j["askPrice"])),
    "okx": ("https://www.okx.com/api/v5/market/ticker?instId=BTC-USDT",
            lambda j: (j["data"][0]["bidPx"], j["data"][0]["askPx"])),
    "bybit": ("https://api.bybit.com/v5/market/tickers?category=spot&symbol=BTCUSDT",
              lambda j: (j["result"]["list"][0]["bid1Price"], j["result"]["list"][0]["ask1Price"])),
    "kraken": ("https://api.kraken.com/0/public/Ticker?pair=XBTUSDT",
               lambda j: (lambda r: (r["b"][0], r["a"][0]))(next(iter(j["result"].values())))),
    "coinbase": ("https://api.exchange.coinbase.com/products/BTC-USDT/ticker",
                 lambda j: (j["bid"], j["ask"])),
}


def fiyat(borsa):
    url, oku = KAYNAK[borsa]
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "paper-bot"})
        with urllib.request.urlopen(req, timeout=3, context=SSL) as r:
            bid, ask = oku(json.load(r))
        return borsa, float(bid), float(ask)
    except Exception as e:  # bir borsa cevap vermezse o saniye atlanır, bot çökmez
        return borsa, None, str(e)[:60]


def hepsi(havuz):
    return {b: (bid, ask) for b, bid, ask in havuz.map(fiyat, AYAR["borsalar"]) if bid is not None}


def en_iyi_firsat(f):
    """Ucuzdan al (ask), pahalıya sat (bid). En büyük net farkı döner: (fark%, eşik%, al, sat) ya da None."""
    en = None
    for a in f:
        for s in f:
            if a == s:
                continue
            fark = (f[s][0] - f[a][1]) / f[a][1] * 100
            esik = AYAR["ucretler_yuzde"][a] + AYAR["ucretler_yuzde"][s] + AYAR["guvenlik_payi_yuzde"]
            if fark > esik and (en is None or fark - esik > en[0] - en[1]):
                en = (fark, esik, a, s)
    return en


def islem_kar(usd, ask, bid, ucret_al, ucret_sat):
    btc = usd * (1 - ucret_al / 100) / ask
    return btc * bid * (1 - ucret_sat / 100) - usd


def yaz(satir):
    yeni = not CSV.exists()
    with CSV.open("a", newline="") as d:
        w = csv.writer(d)
        if yeni:
            w.writerow(["zaman", "tur", "al_borsa", "sat_borsa", "al_fiyat", "sat_fiyat", "fark_yuzde", "esik_yuzde", "kar_usd", "bakiye_usd"])
        w.writerow([datetime.now().isoformat(timespec="seconds")] + satir)


def calis(dakika=None):
    bakiye = baslangic = AYAR["baslangic_bakiye_usd"]
    bitis = time.time() + dakika * 60 if dakika else None
    firsat_say = islem_say = 0
    print("PAPER mod: gerçek emir yok. Durdurmak için Ctrl+C.")
    with ThreadPoolExecutor(len(AYAR["borsalar"])) as havuz:
        try:
            while not bitis or time.time() < bitis:
                bas = time.time()
                f = hepsi(havuz)
                fr = en_iyi_firsat(f)
                if fr:
                    fark, esik, a, s = fr
                    firsat_say += 1
                    yaz(["FIRSAT", a, s, f[a][1], f[s][0], round(fark, 4), round(esik, 4), "", round(bakiye, 2)])
                    time.sleep(AYAR["gecikme_ms"] / 1000)  # emir gecikmesi: fiyat bu arada kayabilir
                    f2 = hepsi(havuz)
                    if a in f2 and s in f2:
                        kar = islem_kar(bakiye, f2[a][1], f2[s][0], AYAR["ucretler_yuzde"][a], AYAR["ucretler_yuzde"][s])
                        bakiye += kar
                        islem_say += 1
                        yaz(["ISLEM", a, s, f2[a][1], f2[s][0], round((f2[s][0] - f2[a][1]) / f2[a][1] * 100, 4), round(esik, 4), round(kar, 4), round(bakiye, 2)])
                fiyatlar = "  ".join(f"{b}:{v[0]:,.1f}" for b, v in f.items())
                print(f"\r{datetime.now():%H:%M:%S}  {fiyatlar}  fırsat:{firsat_say} işlem:{islem_say}  K/Z: {bakiye - baslangic:+.2f} $   ", end="", flush=True)
                time.sleep(max(0, 1 - (time.time() - bas)))
        except KeyboardInterrupt:
            pass
    print(f"\nBitti. Bakiye {bakiye:.2f} $, toplam K/Z {bakiye - baslangic:+.2f} $, fırsat {firsat_say}, işlem {islem_say}. Kayıt: {CSV}")


def test():
    AYAR.update(ucretler_yuzde={"x": 0.1, "y": 0.1}, guvenlik_payi_yuzde=0.05)
    assert en_iyi_firsat({"x": (100, 100), "y": (100.2, 100.2)}) is None  # %0,2 fark < %0,25 eşik
    fr = en_iyi_firsat({"x": (100, 100), "y": (100.3, 100.3)})
    assert fr[2:] == ("x", "y")  # x'ten al, y'de sat
    assert abs(islem_kar(1000, 100, 100, 0.1, 0.1) - (-1.999)) < 1e-9  # fark yoksa sadece ücret kaybı
    print("test ok")


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    test() if arg == "test" else calis(float(arg) if arg else None)
