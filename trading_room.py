#!/usr/bin/env python3
"""ห้องเทรดพิกเซล - หุ้นไทย (ราคาฟรีจาก Yahoo Finance ช้าราว 15 นาที, ข่าวจาก Google News)

วิธีใช้:  python trading_room.py          แล้วเบราว์เซอร์จะเปิดเอง
ทดลอง:   python trading_room.py --demo   ใช้ข้อมูลสมมติ ไม่ต่อเน็ต
หยุด:     กด Ctrl+C
"""
import datetime as dt
import json
import math
import os
import random
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8765
REFRESH_MIN = 15
HERE = os.path.dirname(os.path.abspath(__file__))
CUSTOM = os.path.join(HERE, "my_stocks.json")
INDEX = "^SET.BK"
INDEX2 = "TDEX.BK"   # กองทุนที่วิ่งตาม SET50 ใช้แทนเมื่อ Yahoo ไม่ส่งดัชนี SET
# หุ้นที่เกิดใหม่จากการควบบริษัท: ข้อมูลก่อนวันนี้ใน Yahoo เป็นของบริษัทเดิม จึงตัดทิ้ง
RELISTED = {"BANPU": dt.date(2026, 8, 4)}
FUND_CACHE = os.path.join(HERE, "fundamentals_cache2.json")

# แก้รายชื่อหุ้นได้ที่นี่: "ชื่อย่อ": [หมวด, ...]
STOCKS = {
    "DELTA": ["เทค", "AI"], "HANA": ["เทค", "AI"], "KCE": ["เทค"], "CCET": ["เทค", "AI"],
    "ADVANC": ["เทค", "AI"], "TRUE": ["เทค"], "GULF": ["พลังงาน", "AI"],
    "KBANK": ["แบงก์"], "SCB": ["แบงก์"], "BBL": ["แบงก์"], "KTB": ["แบงก์"],
    "TTB": ["แบงก์"], "TISCO": ["แบงก์"], "KKP": ["แบงก์"],
    "KTC": ["การเงิน"], "MTC": ["การเงิน"], "SAWAD": ["การเงิน"], "TIDLOR": ["การเงิน"], "TLI": ["การเงิน"],
    "PTT": ["พลังงาน"], "PTTEP": ["พลังงาน"], "TOP": ["พลังงาน"], "BCP": ["พลังงาน"],
    "OR": ["พลังงาน"], "GPSC": ["พลังงาน"], "EGCO": ["พลังงาน"], "RATCH": ["พลังงาน"], "BANPU": ["พลังงาน"],
    "CPALL": ["บริโภค"], "CPF": ["บริโภค"], "CRC": ["บริโภค"], "HMPRO": ["บริโภค"],
    "GLOBAL": ["บริโภค"], "CBG": ["บริโภค"], "OSP": ["บริโภค"], "TU": ["บริโภค"], "CPAXT": ["บริโภค"], "MINT": ["บริโภค"],
    "BDMS": ["โรงพยาบาล"], "BH": ["โรงพยาบาล"], "BCH": ["โรงพยาบาล"],
    "AOT": ["ขนส่ง"], "BEM": ["ขนส่ง"], "BTS": ["ขนส่ง"],
    "CPN": ["อสังหา"], "LH": ["อสังหา"], "AP": ["อสังหา"], "SIRI": ["อสังหา"], "WHA": ["อสังหา", "AI"],
    "SCC": ["วัสดุ"], "PTTGC": ["วัสดุ"], "IVL": ["วัสดุ"],
    # หุ้นกลาง เพิ่มไว้ให้ตัวล่าหุ้นพลิกฟื้นมีตัวเลือกมากขึ้น
    "EA": ["พลังงาน"], "BGRIM": ["พลังงาน"], "GUNKUL": ["พลังงาน"], "BCPG": ["พลังงาน"], "CKP": ["พลังงาน"], "IRPC": ["พลังงาน"], "SPRC": ["พลังงาน"],
    "JMART": ["เทค"], "COM7": ["เทค"], "JAS": ["เทค"], "JMT": ["การเงิน"], "SINGER": ["การเงิน"], "BAM": ["การเงิน"], "AEONTS": ["การเงิน"], "BLA": ["การเงิน"],
    "STA": ["วัสดุ"], "STGT": ["วัสดุ"], "TASCO": ["วัสดุ"], "ITC": ["บริโภค"], "ICHI": ["บริโภค"], "SAPPE": ["บริโภค"], "DOHOME": ["บริโภค"], "MEGA": ["บริโภค"],
    "ERW": ["บริโภค"], "CENTEL": ["บริโภค"], "AAV": ["ขนส่ง"], "BA": ["ขนส่ง"], "CHG": ["โรงพยาบาล"],
    "PLANB": ["สื่อ"], "VGI": ["สื่อ"], "BEC": ["สื่อ"], "MAJOR": ["สื่อ"],
    "SPALI": ["อสังหา"], "QH": ["อสังหา"], "ORI": ["อสังหา"], "AMATA": ["อสังหา"],
}

try:
    with open(CUSTOM, encoding="utf-8") as fh:
        STOCKS.update({s: ["เพิ่มเอง"] for s in json.load(fh) if s not in STOCKS})
except (OSError, ValueError):
    pass

STATE = {"status": "loading", "message": "กำลังโหลดราคาหุ้น", "stocks": [], "updated": None, "demo": False,
         "index": None, "rev": 0, "fund": {"done": 0, "all": 0, "ok": 0}, "news": [], "newsAt": None, "newsErr": ""}
FUND = {}
CHARTS = {}      # กราฟเต็มของแต่ละตัว ส่งให้หน้าเว็บเฉพาะตัวที่เปิดดู
INTRA = {}
INTRA_LOCK = threading.Lock()
RAW = {}         # ราคาดิบล่าสุด ใช้คิดคะแนนใหม่เมื่องบการเงินมาถึง
LOCK = threading.RLock()
FULL = {"day": None}
SCORED = {}


# ---------- อินดิเคเตอร์ ----------
def sma(a, n):
    out, s = [], 0.0
    for i, x in enumerate(a):
        s += x
        if i >= n:
            s -= a[i - n]
        out.append(s / n if i >= n - 1 else None)
    return out


def rsi(c, n=14):
    out = [None] * len(c)
    if len(c) <= n:
        return out
    diff = [c[i] - c[i - 1] for i in range(1, len(c))]
    g = sum(max(d, 0) for d in diff[:n]) / n
    l = sum(max(-d, 0) for d in diff[:n]) / n
    for i in range(n, len(c)):
        if i > n:
            d = diff[i - 1]
            g = (g * (n - 1) + max(d, 0)) / n
            l = (l * (n - 1) + max(-d, 0)) / n
        out[i] = 50.0 if g == l == 0 else 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    return out


def obv(c, v):
    out = [0.0]
    for i in range(1, len(c)):
        out.append(out[-1] + (v[i] if c[i] > c[i - 1] else -v[i] if c[i] < c[i - 1] else 0))
    return out


def atr(b, n=14):
    tr = [max(b[i][2] - b[i][3], abs(b[i][2] - b[i - 1][4]), abs(b[i][3] - b[i - 1][4])) for i in range(1, len(b))]
    return sum(tr[-n:]) / min(n, len(tr))


def resample(bars, frame):
    """bars = [date, o, h, l, c, v]"""
    out, last = [], None
    for d, o, h, l, c, v in bars:
        key = d.isocalendar()[:2] if frame == "W" else (d.year, d.month)
        if key != last:
            out.append([d, o, h, l, c, v])
            last = key
        else:
            x = out[-1]
            x[2], x[3], x[4], x[5] = max(x[2], h), min(x[3], l), c, x[5] + v
    return out


def trend(c):
    m = sma(c, 20)
    if len(c) < 25 or m[-5] is None:
        return "na"
    if c[-1] > m[-1] and m[-1] > m[-5]:
        return "up"
    if c[-1] < m[-1] and m[-1] < m[-5]:
        return "down"
    return "side"


def zones(b, a):
    """โซนซื้อ/ขาย จากจุดกลับตัวล่าสุดที่ใกล้ราคาที่สุด"""
    b, w = b[-250:], 5
    p, lows, highs = b[-1][4], [], []
    for i in range(w, len(b) - w):
        seg = b[i - w:i + w + 1]
        if b[i][3] == min(x[3] for x in seg):
            lows.append(b[i][3])
        if b[i][2] == max(x[2] for x in seg):
            highs.append(b[i][2])
    d = max((x for x in lows if x <= p), default=None)
    s = min((x for x in highs if x >= p), default=None)
    return ([d, d + a / 2] if d is not None else None, [s - a / 2, s] if s is not None else None)


def rnd(x, n=2):
    return None if x is None else round(x, n)


def frame_out(b):
    out = {"t": [x[0].isoformat()[:16] for x in b], "v": [int(x[5]) for x in b]}
    for k, i in (("o", 1), ("h", 2), ("l", 3), ("c", 4)):
        out[k] = [rnd(x[i], 3) for x in b]
    return out


# ---------- งานของทีมเอเจนต์ ----------
def price_growth(bars):
    """คะแนนเติบโตสำรองเมื่อไม่มีงบ: ชนะ SET ใน 3, 6, 12 เดือน ช่วงละ 25 + สัดส่วนเดือนที่ชนะใน 6 เดือน x 25"""
    if INDEX not in RAW or len(bars) < 253:
        return None
    ix = {b[0]: b[4] for b in RAW[INDEX][0]}
    pair = [(b[4], ix[b[0]]) for b in bars if b[0] in ix]
    if len(pair) < 253:
        return None
    win = lambda a, b: pair[b][0] / pair[a][0] > pair[b][1] / pair[a][1]
    return 25 * sum(win(-1 - n, -1) for n in (63, 126, 252)) + 25 * sum(win(-22 - 21 * k, -1 - 21 * k) for k in range(6)) / 6


def swings(bars, k):
    """จุดกลับตัวสลับสูง/ต่ำ นับเมื่อราคาย้อนเกิน k เท่าของการแกว่งปกติ จุดสุดท้ายคือปลายของขาที่กำลังวิ่ง"""
    tr = [(b[2] - b[3]) / b[4] for b in bars[-100:]]
    th = k * sum(tr) / len(tr)
    hi = lo = 0
    side, out = 0, []
    for i, b in enumerate(bars):
        if side >= 0 and b[2] >= bars[hi][2]:
            hi = i
        if side <= 0 and b[3] <= bars[lo][3]:
            lo = i
        if side >= 0 and i > hi and b[3] < bars[hi][2] * (1 - th):
            out.append((hi, bars[hi][2]))
            side, lo = -1, i
        elif side <= 0 and i > lo and b[2] > bars[lo][3] * (1 + th):
            out.append((lo, bars[lo][3]))
            side, hi = 1, i
    if side:
        out.append((hi, bars[hi][2]) if side > 0 else (lo, bars[lo][3]))
    return out


WAVE = ["1", "2", "3", "4", "5", "A", "B", "C"]


def elliott(bars, k=4):
    """หาการนับคลื่นที่ไม่ผิดกฎ Elliott และเข้าสัดส่วนฟีโบมากที่สุด เป็นการนับแบบหนึ่งเท่านั้น"""
    if len(bars) < 60:
        return None
    pts = swings(bars[-400:], k)
    base = max(0, len(bars) - 400)
    best = None
    for st in range(max(0, len(pts) - 9), len(pts) - 3):
        q = pts[st:]
        m = len(q) - 1
        d = 1 if q[1][1] > q[0][1] else -1
        y = [d * x[1] for x in q]
        w = [abs(y[i + 1] - y[i]) for i in range(m)]
        # กฎ: 2 ไม่หลุดจุดเริ่ม, 3 ต้องเลย 1 และไม่สั้นสุด, 4 ไม่ทับ 1, 5 เลย 3, ABC ไม่เลยยอด 5 และไม่หลุดจุดเริ่ม
        ok = (y[2] > y[0] and (m == 3 or y[3] > y[1]) and (m < 4 or y[4] > y[1]) and (m < 6 or y[5] > y[3])
              and (m < 5 or w[2] >= min(w[0], w[4])) and (m < 7 or y[7] < y[5]) and (m < 6 or min(y[6:]) > y[0]))
        if not ok:
            continue
        fib = [.382 <= w[1] / w[0] <= .786]
        if m >= 4: fib += [w[2] / w[0] >= 1.5, .2 <= w[3] / w[2] <= .5]
        if m >= 6: fib.append(.5 <= w[4] / w[0] <= 1.7)
        if m >= 7: fib.append(.382 <= w[6] / w[5] <= .8)
        score = m + 4 * sum(fib) / len(fib) + 3 * (max(y) - min(y)) / (max(x[1] for x in pts[-9:]) - min(x[1] for x in pts[-9:]))
        if best and score <= best[0]:
            continue
        target = {3: y[2] + 1.618 * w[0], 4: y[3] - .382 * w[2], 5: y[4] + w[0] if m >= 5 else 0,
                  6: y[5] - .382 * (y[5] - y[0]) if m >= 6 else 0, 7: y[6] + .5 * w[5] if m >= 7 else 0,
                  8: y[7] - w[5] if m >= 8 else 0}[m] * d
        stop = q[{3: 0, 4: 1, 5: 4, 6: 5, 7: 5, 8: 5}[m]][1]
        best = (score, {"dir": "up" if d > 0 else "down", "wave": WAVE[m - 1], "fib": [sum(fib), len(fib)], "sure": m > 3 or y[3] > y[1],
                        "target": rnd(target) if target > 0 else None, "stop": rnd(stop),
                        "pts": [[bars[base + x[0]][0].isoformat(), rnd(x[1], 3), "0" if i == 0 else WAVE[i - 1]] for i, x in enumerate(q)]})
    return best and best[1]


def turnaround(bars, wk, ob, f, cats, ew):
    """หุ้นที่เคยขึ้นสูงแล้วตกหนัก: กราฟ 45 + วอลุ่ม 35 + พื้นฐาน 20 คืน None ถ้าไม่เข้าเงื่อนไข"""
    n, p = len(bars), bars[-1][4]
    if n < 300:
        return None
    ip = max(range(n), key=lambda i: bars[i][2])
    it = min(range(ip, n), key=lambda i: bars[i][3])
    peak, low = bars[ip][2], bars[it][3]
    drop, now = 1 - low / peak, 1 - p / peak
    before = min(x[3] for x in bars[:ip + 1])
    # ต้องเคยวิ่งขึ้นอย่างน้อย 50% (ถ้ายอดอยู่ต้นข้อมูลจะเช็กไม่ได้ ให้ผ่าน), ตกจากยอด 50% ขึ้นไป, ตอนนี้ยังต่ำกว่ายอด 35% ขึ้นไป
    if drop < .5 or now < .35 or (ip >= 250 and peak / before < 1.5):
        return None
    year = range(n - 250, n)
    base = n - 1 - min(year, key=lambda i: (bars[i][3], -i))
    wc = [x[4] for x in wk]
    w30 = sma(wc, 30)
    over = w30[-1] is not None and p > w30[-1]
    flat = w30[-1] is not None and w30[-5] is not None and w30[-1] >= w30[-5]
    v = [x[5] for x in bars]
    up = sum(v[i] for i in range(n - 60, n) if bars[i][4] > bars[i - 1][4])
    dn = sum(v[i] for i in range(n - 60, n) if bars[i][4] < bars[i - 1][4])
    ratio = up / dn if dn else 0
    v20, v120 = sum(v[-20:]) / 20, sum(v[-120:]) / 120
    o = ob[-120:]
    climax = any(v[i] >= 3 * sum(v[i - 60:i]) / 60 > 0 for i in range(max(60, it - 10), min(n, it + 11)))
    roe, eg, rg, pb, de = (f.get(k) for k in ("returnOnEquity", "earningsGrowth", "revenueGrowth", "priceToBook", "debtToEquity"))
    bank = bool({"แบงก์", "การเงิน"} & set(cats))
    checks = [
        ["กราฟ", "ไม่ทำจุดต่ำสุดใหม่มา 60 วันขึ้นไป", base >= 60, 10],
        ["กราฟ", "จุดต่ำยกตัวขึ้น", min(x[3] for x in bars[-20:]) > min(x[3] for x in bars[-80:-20]), 10],
        ["กราฟ", "ราคาเหนือเส้นเฉลี่ย 30 สัปดาห์", over, 10],
        ["กราฟ", "เส้นเฉลี่ย 30 สัปดาห์หยุดลงแล้ว", flat, 5],
        ["กราฟ", "ทะลุจุดสูงสุด 60 วัน", p > max(x[2] for x in bars[-61:-1]), 5],
        ["กราฟ", "Elliott รายสัปดาห์: ขาขึ้นคลื่น 3 หรือ 5 หรือขาลงครบ 5 แล้วเริ่มเด้ง",
         None if not ew else (ew["dir"] == "up" and ew["wave"] in "35" and ew["sure"]) or (ew["dir"] == "down" and ew["wave"] in "ABC"), 5],
        ["วอลุ่ม", f"วอลุ่มวันขึ้นมากกว่าวันลง 1.2 เท่า (ตอนนี้ {ratio:.1f})", ratio >= 1.2, 10],
        ["วอลุ่ม", "วอลุ่ม 20 วันเพิ่มขึ้นพร้อมราคาขึ้น", v20 >= 1.2 * v120 and p > bars[-21][4], 10],
        ["วอลุ่ม", "OBV สูงกว่า 60 วันก่อน", ob[-1] > ob[-61], 5],
        ["วอลุ่ม", "OBV อยู่ใกล้จุดสูงสุด 120 วัน", max(o) > min(o) and (o[-1] - min(o)) / (max(o) - min(o)) >= .8, 5],
        ["วอลุ่ม", "มีแรงเทขายหนักแถวจุดต่ำสุด (3 เท่าของปกติ)", climax, 5],
        ["พื้นฐาน", "ยังมีกำไร (ROE เป็นบวก)", None if roe is None else roe > 0, 8],
        ["พื้นฐาน", "กำไรกลับมาโต", None if eg is None else eg > 0, 6],
        ["พื้นฐาน", "P/BV ไม่เกิน 1.5 เท่า", None if pb is None else 0 < pb <= 1.5, 6],
    ]
    score = sum(w for _, _, ok, w in checks if ok)
    if roe is None:
        fund = "ไม่มีงบ"
    elif roe <= 0:
        fund = "ขาดทุน"
    elif not bank and de is not None and de > 200:
        fund = "หนี้สูง"
    elif (eg or 0) > 0 or (rg or 0) > 0:
        fund = "ผ่าน"
    else:
        fund = "ยังไม่ฟื้น"
    stage = "ยังลงอยู่" if base < 20 else "เริ่มกลับตัว" if over and flat else "สร้างฐาน" if base >= 60 else "เพิ่งหยุดลง"
    vol = sum(w for g, _, ok, w in checks if g == "วอลุ่ม" and ok)
    verdict = ("อย่าเพิ่ง" if stage == "ยังลงอยู่" or fund == "ขาดทุน" else
               "น่าศึกษาต่อ" if stage == "เริ่มกลับตัว" and vol >= 20 and fund == "ผ่าน" and score >= 60 else "รอยืนยัน")
    return {"score": score, "drop": rnd(drop * 100, 0), "now": rnd(now * 100, 0), "peak": rnd(peak), "low": rnd(low),
            "peakAt": bars[ip][0].isoformat(), "lowAt": bars[it][0].isoformat(), "base": base, "ratio": rnd(ratio, 1), "vol": vol,
            "stage": stage, "fund": fund, "verdict": verdict, "de": None if de is None or bank else rnd(de / 100, 1),
            "checks": [[g, t, None if ok is None else bool(ok), w] for g, t, ok, w in checks]}


def analyse(sym, cats, bars, divs, f):
    fresh = sym in RELISTED and (bars[-1][0] - RELISTED[sym]).days < 400
    if fresh:
        f = {}   # งบใน Yahoo อาจเป็นของบริษัทก่อนควบ
    c, v = [x[4] for x in bars], [x[5] for x in bars]
    p, a = c[-1], atr(bars)
    s50, s200 = sma(c, 50)[-1], sma(c, 200)[-1]
    r, ob = rsi(c)[-1], obv(c, v)
    avg_v = sum(v[-21:-1]) / 20
    vr = v[-1] / avg_v if avg_v else 0
    atrp = a / p * 100
    hi20 = max(x[2] for x in bars[-21:-1])
    lo20 = min(x[3] for x in bars[-21:-1])
    wk, mo = resample(bars, "W"), resample(bars, "M")
    tr = {"D": trend(c), "W": trend([x[4] for x in wk]), "M": trend([x[4] for x in mo])}
    today = bars[-1][0]
    dy = sum(x for d, x in divs if (today - d).days <= 365) / p * 100
    years = sum(any(365 * k <= (today - d).days < 365 * (k + 1) for d, _ in divs) for k in range(5))
    obv_up = ob[-1] > ob[-21]
    dz, sz = zones(bars, a)

    # 1 สแกน
    sig = []
    if p > hi20: sig.append("ทะลุจุดสูงสุด 20 วัน")
    if p < lo20: sig.append("หลุดจุดต่ำสุด 20 วัน")
    if vr >= 1.5: sig.append(f"วอลุ่ม {vr:.1f} เท่าของปกติ")
    if r is not None and r >= 70: sig.append(f"RSI ร้อน {r:.0f}")
    if r is not None and r <= 30: sig.append(f"RSI ต่ำ {r:.0f}")
    if dz and p <= dz[1]: sig.append("อยู่ในโซนแรงซื้อ")
    if sz and p >= sz[0]: sig.append("ชนโซนแรงขาย")
    if obv_up and p < c[-21]: sig.append("OBV ขึ้นสวนราคา")

    if fresh: sig.append(f"บริษัทใหม่หลังควบรวม ข้อมูลมีแค่ {len(bars)} วัน")

    # 3 เก็งกำไร
    sp = (20 * (s50 is not None and p > s50) + 15 * (s200 is not None and s50 > s200)
          + 15 * (r is not None and 50 <= r < 70) + 15 * (vr >= 1.5) + 15 * (p > hi20)
          + 10 * obv_up + 10 * (atrp >= 2))
    # 4 ปันผล
    dv = (min(dy, 8) / 8 * 45 + years * 5 + 15 * (atrp < 2) + 15 * (s200 is not None and p > s200)) if dy > 0 else 0
    # หุ้นเติบโต ต้องมีงบการเงิน
    rg, eg, roe = f.get("revenueGrowth"), f.get("earningsGrowth"), f.get("returnOnEquity")
    gr = None
    if rg is not None:
        gr = (max(0, min(rg, .4)) / .4 * 40 + 20 * ((eg or 0) > 0) + 20 * ((roe or 0) >= .15) + 20 * (tr["W"] == "up"))
    by_price = gr is None
    if by_price:
        gr = price_growth(bars)

    # 2 คัดแยก
    types = []
    if rg is not None and rg >= .10 and (eg or 0) > 0: types.append("เติบโต")
    if dy >= 4 and years >= 4: types.append("ปันผล")
    if atrp >= 2.5 or vr >= 2: types.append("เก็งกำไร")
    ewd, eww = (next((e for e in (elliott(b, k) for k in (4, 3, 5.5)) if e), None) for b in (bars, wk))
    turn = turnaround(bars, wk, ob, f, cats, eww)
    if turn and turn["stage"] != "ยังลงอยู่": types.append("พลิกฟื้น")
    types = types or ["ทั่วไป"]

    # 6 ตัดเกรด: 70% จากสไตล์ที่เด่นสุด + 10 คะแนนต่อกรอบเวลาที่เป็นขาขึ้น
    best, style = max([(sp, "เก็งกำไร"), (dv, "ปันผล"), (gr or 0, "เติบโต")])
    total = best * .7 + 10 * sum(x == "up" for x in tr.values())
    grade = "A" if total >= 75 else "B" if total >= 60 else "C" if total >= 45 else "D"

    stop = p - 2 * a
    if dz and 0 < p - (dz[0] - a / 4) <= 3 * a:
        stop = dz[0] - a / 4
    CHARTS[sym] = {"D": frame_out(bars), "W": frame_out(wk), "M": frame_out(mo)}
    return {
        "sym": sym, "cats": cats, "types": types, "price": rnd(p), "chg": rnd((p / c[-2] - 1) * 100),
        "date": today.isoformat(), "rsi": rnd(r, 0), "vr": rnd(vr, 1), "atrp": rnd(atrp, 1), "obvUp": obv_up,
        "signals": sig, "trend": tr, "dy": rnd(dy, 1), "divYears": years, "spec": round(sp), "div": round(dv),
        "grow": None if gr is None else round(gr), "turn": turn, "ew": {"D": ewd, "W": eww}, "growP": by_price and gr is not None, "total": round(total), "grade": grade, "style": style + (" (จากราคา)" if style == "เติบโต" and by_price else ""),
        "demand": dz and [rnd(x) for x in dz], "supply": sz and [rnd(x) for x in sz], "stop": rnd(stop),
        "pe": rnd(f.get("trailingPE"), 1), "pbv": rnd(f.get("priceToBook")),
        "rg": None if rg is None else rnd(rg * 100, 1),
        "r1": rnd((p / c[-22] - 1) * 100, 1), "r3": rnd((p / c[-64] - 1) * 100, 1) if len(c) > 64 else None,
        "a50": s50 is not None and p > s50, "a200": s200 is not None and p > s200,
        "nh": p >= max(c[-250:]), "nl": p <= min(c[-250:]), "off": rnd((p / max(x[2] for x in bars[-250:]) - 1) * 100, 1),
        "mini": [[rnd(x[i], 3) for i in (1, 2, 3, 4)] for x in bars[-28:]],
    }


# ---------- นักข่าว: จับคู่ข่าวกับหุ้นด้วยคำสำคัญ ----------
NAMES = {
    "DELTA": "เดลต้า", "HANA": "ฮานา ไมโคร", "KCE": "เคซีอี", "CCET": "แคล-คอมพ์", "ADVANC": "เอไอเอส|แอดวานซ์|\\bAIS\\b",
    "TRUE": "ทรู คอร์ป|True Corp", "GULF": "กัลฟ์", "KBANK": "กสิกร|Kasikorn", "SCB": "ไทยพาณิชย์|เอสซีบี",
    "BBL": "แบงก์กรุงเทพ|ธนาคารกรุงเทพ|Bangkok Bank", "KTB": "(?<!บัตร)กรุงไทย(?!คาร์)|Krungthai", "TTB": "ทีเอ็มบี", "TISCO": "ทิสโก้",
    "KKP": "เกียรตินาคิน", "KTC": "บัตรกรุงไทย", "MTC": "เมืองไทย แคปปิตอล", "SAWAD": "ศรีสวัสดิ์", "TIDLOR": "ติดล้อ", "TLI": "ไทยประกันชีวิต",
    "PTT": "ปตท\\.(?!สผ)", "PTTEP": "ปตท\\.สผ", "TOP": "ไทยออยล์|Thai Oil", "BCP": "บางจาก", "OR": "โออาร์|PTT Oil and Retail",
    "GPSC": "โกลบอล เพาเวอร์", "EGCO": "เอ็กโก", "RATCH": "ราช กรุ๊ป", "BANPU": "บ้านปู", "CPALL": "ซีพี ออลล์|เซเว่น", "CPF": "ซีพีเอฟ|เจริญโภคภัณฑ์อาหาร",
    "CRC": "เซ็นทรัล รีเทล|Central Retail", "HMPRO": "โฮมโปร", "GLOBAL": "โกลบอลเฮ้าส์|สยามโกลบอล", "CBG": "คาราบาว", "OSP": "โอสถสภา", "TU": "ไทยยูเนี่ยน|Thai Union",
    "CPAXT": "ซีพี แอ็กซ์ตร้า|แม็คโคร", "MINT": "ไมเนอร์", "BDMS": "กรุงเทพดุสิต", "BH": "บำรุงราษฎร์|Bumrungrad", "BCH": "บางกอก เชน",
    "AOT": "ท่าอากาศยานไทย|Airports of Thailand", "BEM": "ทางด่วนและรถไฟฟ้า", "BTS": "บีทีเอส", "CPN": "เซ็นทรัลพัฒนา", "LH": "แลนด์ แอนด์ เฮ้าส์",
    "AP": "เอพี ไทยแลนด์", "SIRI": "แสนสิริ", "WHA": "ดับบลิวเอชเอ", "SCC": "ปูนซิเมนต์ไทย|เอสซีจี|\\bSCG\\b", "PTTGC": "พีทีที โกลบอล", "IVL": "อินโดรามา|Indorama",
    "EA": "พลังงานบริสุทธิ์", "BGRIM": "บี.กริม", "GUNKUL": "กันกุล", "BCPG": "บีซีพีจี", "IRPC": "ไออาร์พีซี", "SPRC": "สตาร์ ปิโตรเลียม", "JMART": "เจมาร์ท",
    "COM7": "คอมเซเว่น", "JAS": "จัสมิน", "JMT": "เจเอ็มที", "SINGER": "ซิงเกอร์", "BAM": "บสก", "AEONTS": "อิออน", "BLA": "กรุงเทพประกันชีวิต", "STA": "ศรีตรัง",
    "STGT": "ศรีตรังโกลฟส์", "TASCO": "ทิปโก้แอสฟัลท์", "ITC": "ไอ-เทล", "ICHI": "อิชิตัน", "SAPPE": "เซ็ปเป้", "DOHOME": "ดูโฮม", "MEGA": "เมก้า ไลฟ์", "ERW": "ดิ เอราวัณ",
    "CENTEL": "เซ็นทารา", "AAV": "เอเชีย เอวิเอชั่น|ไทยแอร์เอเชีย", "BA": "บางกอกแอร์เวย์ส", "CHG": "จุฬารัตน์", "PLANB": "แพลน บี", "VGI": "วีจีไอ", "BEC": "บีอีซี",
    "MAJOR": "เมเจอร์ ซีนีเพล็กซ์", "SPALI": "ศุภาลัย", "QH": "ควอลิตี้เฮ้าส์", "ORI": "ออริจิ้น", "AMATA": "อมตะ คอร์ป",
}
AMBIGUOUS = {"OR", "TOP", "TRUE", "GLOBAL", "AP", "BH", "LH", "TU", "MINT", "HANA", "DELTA", "GULF", "EA", "BA", "MEGA", "MAJOR", "SINGER", "ORI", "ITC", "JAS", "STA"}
THEMES = [
    ("น้ำมันและก๊าซ", r"น้ำมัน|โอเปก|ก๊าซธรรมชาติ|\boil\b|crude|OPEC|\bLNG\b", ["พลังงาน", "ขนส่ง"], "ราคาพลังงานเป็นรายได้ของกลุ่มพลังงาน และเป็นต้นทุนของขนส่ง"),
    ("ดอกเบี้ย", r"ดอกเบี้ย|กนง\.|เฟด|\bFed\b|Federal Reserve|interest rate|rate cut", ["แบงก์", "การเงิน", "อสังหา"], "ดอกเบี้ยกระทบกำไรแบงก์ ต้นทุนสินเชื่อ และกำลังซื้อบ้าน"),
    ("AI และชิป", r"\bAI\b|ปัญญาประดิษฐ์|เซมิคอน|ชิป(?!ปิ้ง)|semiconductor|Nvidia|ดาต้าเซ็นเตอร์|data cent", ["AI", "เทค"], "ความต้องการ AI โยงถึงชิ้นส่วนอิเล็กทรอนิกส์ ดาต้าเซ็นเตอร์ และไฟฟ้า"),
    ("ท่องเที่ยว", r"ท่องเที่ยว|touris", ["ขนส่ง", "บริโภค", "โรงพยาบาล"], "จำนวนนักท่องเที่ยวโยงถึงสนามบิน ค้าปลีก โรงแรม และคนไข้ต่างชาติ"),
    ("ค่าเงินบาท", r"เงินบาท|บาทแข็ง|บาทอ่อน|\bbaht\b", ["เทค", "บริโภค"], "ค่าเงินกระทบรายได้ของบริษัทส่งออก"),
    ("ภาษีการค้า", r"ภาษีนำเข้า|ภาษีทรัมป์|สงครามการค้า|tariff|trade war", ["เทค", "วัสดุ"], "ภาษีการค้ากระทบผู้ส่งออกและราคาวัสดุ"),
    ("กำลังซื้อ", r"เงินเฟ้อ|กำลังซื้อ|ค่าแรง|กระตุ้นเศรษฐกิจ|inflation|consumer spending", ["บริโภค", "การเงิน"], "กำลังซื้อกระทบยอดขายค้าปลีกและคุณภาพสินเชื่อ"),
    ("บ้านและคอนโด", r"อสังหา|คอนโด|property market", ["อสังหา", "วัสดุ"], "ตลาดบ้านโยงถึงผู้พัฒนาโครงการและวัสดุก่อสร้าง"),
]
GOOD = r"กำไรเพิ่ม|กำไรโต|กำไรพุ่ง|พุ่ง|ปรับขึ้น|ทำนิวไฮ|ฟื้นตัว|เติบโต|surge|rall(y|ies)|jump|gain|record high|beats?\b"
BAD = r"ขาดทุน|กำไรลด|ร่วง|ดิ่ง|ทรุด|ปรับลง|ชะลอ|หดตัว|กังวล|plunge|slump|\bfalls?\b|tumble|drops?\b|loss|fears?\b|misses"
FEEDS = [
    ("ไทย", "ตลาดหุ้นไทย SET when:3d"), ("ไทย", "หุ้นไทย กำไร ปันผล when:3d"), ("ไทย", "เศรษฐกิจไทย กนง. ส่งออก ท่องเที่ยว when:3d"),
    ("ต่างประเทศ", "Federal Reserve interest rates markets when:2d"), ("ต่างประเทศ", "oil prices OPEC when:2d"),
    ("ต่างประเทศ", "Nvidia AI semiconductor stocks when:2d"), ("ต่างประเทศ", "tariff trade Asia markets when:2d"),
]
NEWS_CACHE = {}


def tag_news(title):
    syms = [s for s in list(STOCKS) if (s not in AMBIGUOUS and re.search(rf"(?<![A-Za-z]){re.escape(s)}(?![A-Za-z])", title))
            or re.search(NAMES.get(s, r"(?!)"), title)]
    th = [(n, c, why) for n, rx, c, why in THEMES if re.search(rx, title, re.I)]
    g, b = bool(re.search(GOOD, title, re.I)), bool(re.search(BAD, title, re.I))
    return {"syms": syms, "themes": [x[0] for x in th], "cats": sorted({c for x in th for c in x[1]}),
            "why": " / ".join(x[2] for x in th), "tone": "บวก" if g and not b else "ลบ" if b and not g else "กลาง"}


def parse_rss(raw, scope):
    out = []
    for it in ET.fromstring(raw).iter("item"):
        title, src, link = it.findtext("title") or "", it.findtext("source") or "", it.findtext("link") or ""
        if src and title.endswith(" - " + src):
            title = title[:-len(src) - 3]
        try:
            at = parsedate_to_datetime(it.findtext("pubDate")).timestamp()
        except (TypeError, ValueError):
            continue
        if title and link.startswith("https://"):
            out.append({"title": title, "src": src, "url": link, "at": at, "scope": scope, **tag_news(title)})
    return out


def fetch_news(query, scope):
    loc = "hl=th&gl=TH&ceid=TH:th" if scope == "ไทย" else "hl=en-US&gl=US&ceid=US:en"
    req = urllib.request.Request(f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&{loc}",
                                 headers={"User-Agent": "Mozilla/5.0"})
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except ImportError:
        pass
    with urllib.request.urlopen(req, timeout=20, context=ctx) as res:
        return parse_rss(res.read(), scope)


def refresh_news():
    seen, out, err = set(), [], ""
    for scope, q in FEEDS:
        try:
            for x in fetch_news(q, scope)[:25]:
                if x["title"] not in seen:
                    seen.add(x["title"])
                    out.append(x)
        except Exception as e:
            err = str(e)
    if out:
        out.sort(key=lambda x: (bool(x["syms"] or x["cats"]), x["at"]), reverse=True)
        STATE["news"] = out[:90]
        STATE["newsErr"] = ""
        STATE["newsAt"] = dt.datetime.now().strftime("%d/%m/%Y %H:%M")
    else:
        STATE["newsErr"] = "โหลดข่าวไม่สำเร็จ: " + (err or "ไม่มีข่าวส่งกลับมา")


def news_worker():
    while True:
        refresh_news()
        print("ข่าว", len(STATE["news"]), "หัวข้อ", STATE["newsErr"])
        time.sleep(1800 if not STATE["newsErr"] else 300)


def stock_news(sym):
    hit = NEWS_CACHE.get(sym)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    word = NAMES.get(sym, re.escape(sym)).split("|")[0]
    word = re.sub(r"\(\?<?!.*?\)|\\b", "", word).replace("\\.", ".")
    items = sorted(fetch_news(f'"{word}" หุ้น when:30d', "ไทย"), key=lambda x: -x["at"])[:12]
    NEWS_CACHE[sym] = (time.time(), items)
    return items


# ---------- ข้อมูล ----------
def ensure_yfinance():
    try:
        import yfinance  # noqa: F401
    except ImportError:
        print("ติดตั้ง yfinance ครั้งแรก รอสักครู่...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "yfinance"])


def parse_download(df, tickers, least=60):
    out = {}
    have = set(df.columns.get_level_values(0))
    for t in tickers:
        if t not in have:
            continue
        x = df[t].dropna(subset=["Open", "High", "Low", "Close"])
        bars = [[i.date(), float(o), float(h), float(l), float(c), 0.0 if math.isnan(v) else float(v)]
                for i, o, h, l, c, v in zip(x.index, x["Open"], x["High"], x["Low"], x["Close"], x["Volume"])]
        divs = []
        if "Dividends" in x:
            divs = [(i.date(), float(d)) for i, d in x["Dividends"].items() if d and d > 0]
        if len(bars) >= least:
            out[t] = (bars, divs)
    return out


def download(tickers, period="10y"):
    import yfinance as yf
    df = yf.download(tickers, period=period, interval="1d", group_by="ticker",
                     auto_adjust=False, actions=True, progress=False, threads=True)
    return parse_download(df, tickers, 60 if period == "10y" else 1)


def rank(res, index):
    """RS = อันดับแรงของราคา 3 เดือนเทียบกับหุ้นทุกตัวในลิสต์ (99 = แรงสุด)"""
    vals = sorted(x["r3"] for x in res if x["r3"] is not None)
    ix = (index["c"][-1] / index["c"][-64] - 1) * 100 if index and len(index["c"]) > 64 else None
    for x in res:
        ok = x["r3"] is not None
        x["rs"] = max(1, round(sum(v <= x["r3"] for v in vals) / len(vals) * 99)) if ok else None
        x["vsSet"] = rnd(x["r3"] - ix, 1) if ok and ix is not None else None


def average_index():
    """ใช้แทนเมื่อโหลดดัชนีไม่ได้: ผลตอบแทนเฉลี่ยเท่ากันทุกตัว"""
    ret = {}
    for ch in list(CHARTS.values()):
        d = ch["D"]
        for i in range(1, len(d["c"])):
            ret.setdefault(d["t"][i], []).append(d["c"][i] / d["c"][i - 1] - 1)
    v, out = 1000.0, {"name": "ค่าเฉลี่ยหุ้นในลิสต์", "t": [], "c": []}
    for t in sorted(ret):
        v *= 1 + sum(ret[t]) / len(ret[t])
        out["t"].append(t)
        out["c"].append(rnd(v))
    return out


def holes(bars):
    """วันแรกที่ข้อมูลรายวันขาดเกิน 12 วัน ในราว 1 ปีล่าสุด"""
    b = bars[-250:]
    return next((b[i - 1][0] for i in range(1, len(b)) if (b[i][0] - b[i - 1][0]).days > 12), None)


def repair(sym, bars):
    """เติมวันที่ขาดด้วยกราฟรายชั่วโมง ถ้าเติมไม่ครบคืน None เพื่อไม่ให้คิดคะแนนจากข้อมูลผิด"""
    if not holes(bars):
        return bars
    try:
        import yfinance as yf
        df = yf.Ticker(sym + ".BK").history(period="6mo", interval="60m", auto_adjust=False).dropna(subset=["Open", "High", "Low", "Close"])
        if df.index.tz is not None:
            df = df.tz_convert("Asia/Bangkok")
        have, day = {b[0] for b in bars}, {}
        for i, o, h, l, c, v in zip(df.index, df["Open"], df["High"], df["Low"], df["Close"], df["Volume"]):
            d, v = i.date(), 0.0 if math.isnan(v) else float(v)
            if d in have:
                continue
            x = day.setdefault(d, [d, float(o), float(h), float(l), float(c), 0.0])
            x[2], x[3], x[4], x[5] = max(x[2], float(h)), min(x[3], float(l)), float(c), x[5] + v
        bars = sorted(bars + list(day.values()), key=lambda b: b[0])
    except Exception as e:
        print("เติมข้อมูลไม่ได้", sym, e)
    return None if holes(bars) else bars


def clean(sym, bars, divs):
    start = RELISTED.get(sym)
    if start:
        bars, divs = [b for b in bars if b[0] >= start and b[5] > 0], [d for d in divs if d[0] >= start]
    bars = repair(sym, bars)
    if start and bars:   # กราฟรายชั่วโมงที่เอามาเติมอาจมีวันก่อนควบติดมา
        bars = [b for b in bars if b[0] >= start]
    return (bars, divs) if bars and len(bars) >= 60 else None


def refresh():
    tick = {s + ".BK": s for s in list(STOCKS)}
    today = dt.date.today()
    if FULL["day"] == today:
        got = {}
        for t, (bars, divs) in download(list(tick) + [INDEX, INDEX2], "1mo").items():
            old = RAW.get(INDEX if t in (INDEX, INDEX2) else tick.get(t))
            if t in (INDEX, INDEX2) and (t == INDEX) != (STATE.get("indexName") == "SET Index"):
                continue
            if old:
                first = bars[0][0]
                got[t] = ([b for b in old[0] if b[0] < first] + bars, [d for d in old[1] if d[0] < first] + divs)
    else:
        got = download(list(tick) + [INDEX, INDEX2])
        lost = [t for t in tick if t not in got]
        if got and lost:
            try:
                got.update(download(lost))
            except Exception as e:
                print("ลองโหลดตัวที่ขาดซ้ำไม่ได้:", e)
        if len(got) > len(tick) / 2:
            FULL["day"] = today
    ix, ix2 = got.pop(INDEX, None), got.pop(INDEX2, None)
    if not ix or len(ix[0]) < 253:
        ix, STATE["indexName"] = ix2, "TDEX (ตาม SET50)"
    else:
        STATE["indexName"] = "SET Index"
    if not got:
        raise RuntimeError("Yahoo ไม่ส่งข้อมูลกลับมา")
    with LOCK:
        for t, v in got.items():
            v = clean(tick[t], *v)
            if v:
                RAW[tick[t]] = v
            else:
                RAW.pop(tick[t], None)
        if ix:
            RAW[INDEX] = ix
        rescore([s for t, s in tick.items() if s not in RAW])
        STATE["updated"] = dt.datetime.now().strftime("%d/%m/%Y %H:%M")


def rescore(missing=None, only=None):
    with LOCK:
        res = []
        for s, cats in list(STOCKS.items()):
            if s in RAW and (only is None or s in only or s not in SCORED):
                try:
                    SCORED[s] = analyse(s, cats, *RAW[s], FUND.get(s, {}))
                except Exception as e:
                    print("ข้าม", s, e)
            if s in RAW and s in SCORED:
                res.append(SCORED[s])
        ix = RAW.get(INDEX)
        index = {"name": STATE.get("indexName", "SET Index"), "t": [b[0].isoformat() for b in ix[0]], "c": [rnd(b[4]) for b in ix[0]]} if ix else average_index()
        rank(res, index)
        STATE.update(status="ok", message="", stocks=res, index=index, rev=STATE["rev"] + 1)
        if missing is not None:
            STATE["missing"] = missing


def add_stock(sym):
    if not re.fullmatch(r"[A-Z0-9&-]{1,12}", sym):
        return {"error": "ใส่ชื่อย่อหุ้น เช่น PTT"}
    if sym in CHARTS:
        return {"ok": True}
    if STATE["demo"] or not STATE["stocks"]:
        return {"error": "ยังเพิ่มหุ้นไม่ได้ในตอนนี้"}
    try:
        got = download([sym + ".BK"])
        if not got:
            return {"error": f"ไม่พบ {sym} ใน Yahoo หรือมีข้อมูลไม่พอ"}
    except Exception as e:
        return {"error": f"โหลดไม่สำเร็จ: {e}"}
    with LOCK:
        RAW[sym] = got[sym + ".BK"]
        STOCKS.setdefault(sym, ["เพิ่มเอง"])
        rescore(only={sym})
    threading.Thread(target=load_fundamentals, daemon=True).start()
    with open(CUSTOM, "w", encoding="utf-8") as fh:
        json.dump([s for s, c in STOCKS.items() if c == ["เพิ่มเอง"]], fh)
    return {"ok": True}


def intraday(sym, minutes):
    """กราฟราย 15 นาที (60 วัน) และ 1 ชั่วโมง (6 เดือน) โหลดเมื่อเปิดดู จำไว้ 10 นาที"""
    with INTRA_LOCK:
        hit = INTRA.get((sym, minutes))
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        import yfinance as yf
        df = yf.Ticker(sym + ".BK").history(period="60d" if minutes == "15" else "6mo",
                                            interval=minutes + "m", auto_adjust=False)
        df = df.dropna(subset=["Open", "High", "Low", "Close"])
        if df.empty:
            raise RuntimeError("ไม่มีข้อมูล")
        if df.index.tz is not None:
            df = df.tz_convert("Asia/Bangkok")
        out = frame_out([[i, float(o), float(h), float(l), float(c), 0.0 if math.isnan(v) else float(v)]
                         for i, o, h, l, c, v in zip(df.index, df["Open"], df["High"], df["Low"], df["Close"], df["Volume"])])
        INTRA[(sym, minutes)] = (time.time(), out)
        return out


def chart_data(query):
    q = urllib.parse.parse_qs(query)
    sym, fr = q.get("s", [""])[0], q.get("f", [""])[0]
    try:
        if sym in CHARTS and fr in ("D", "W", "M"):
            return CHARTS[sym][fr]
        if sym in STOCKS and fr in ("15", "60"):
            return intraday(sym, fr)
    except Exception as e:
        return {"error": str(e)}
    return {"error": "ไม่มีกราฟนี้"}


def pick_row(df, *names):
    """คืนค่าของแถวงบ เรียงใหม่ไปเก่า"""
    for n in names:
        if df is not None and n in df.index:
            return [float(x) for x in df.loc[n].sort_index(ascending=False).dropna()]
    return []


def growth(q, y):
    """เทียบไตรมาสเดียวกันปีก่อน ถ้าไม่มีใช้งบปีเทียบปีก่อน"""
    for a, k in ((q, 4), (y, 1)):
        if len(a) > k and a[k] > 0:
            return a[0] / a[k] - 1
    return None


def from_statements(tk, price):
    """คำนวณเองจากงบกำไรขาดทุนและงบดุล ใช้เมื่อข้อมูลสรุปของ Yahoo ไม่มา"""
    q, y = tk.quarterly_income_stmt, tk.income_stmt
    out = {"revenueGrowth": growth(pick_row(q, "Total Revenue", "Operating Revenue"), pick_row(y, "Total Revenue", "Operating Revenue"))}
    nq, ny = pick_row(q, "Net Income"), pick_row(y, "Net Income")
    out["earningsGrowth"] = growth(nq, ny)
    bal = tk.balance_sheet
    eq, sh = pick_row(bal, "Stockholders Equity", "Common Stock Equity"), pick_row(bal, "Ordinary Shares Number", "Share Issued")
    profit = ny[0] if ny else None
    if eq and eq[0] > 0:
        if profit is not None:
            out["returnOnEquity"] = profit / eq[0]
        if sh and price:
            out["priceToBook"] = price * sh[0] / eq[0]
    debt = pick_row(bal, "Total Debt")
    if debt and eq and eq[0] > 0:
        out["debtToEquity"] = debt[0] / eq[0] * 100
    if sh and price and profit and profit > 0:
        out["trailingPE"] = price * sh[0] / profit
    return {k: v for k, v in out.items() if v is not None and math.isfinite(v)}


FUND_KEYS = ("revenueGrowth", "earningsGrowth", "returnOnEquity", "trailingPE", "priceToBook", "debtToEquity")
FUND_LOCK = threading.Lock()


def load_fundamentals():
    """งบการเงินโหลดช้า จึงทำเบื้องหลัง จำไว้ 1 วัน และลองใหม่เฉพาะตัวที่ยังขาด"""
    import yfinance as yf
    with FUND_LOCK:
        if not FUND:
            try:
                with open(FUND_CACHE, encoding="utf-8") as fh:
                    cached = json.load(fh)
                if time.time() - cached["at"] < 86400:
                    FUND.update({k: v for k, v in cached["data"].items() if v.get("revenueGrowth") is not None})
            except (OSError, ValueError, KeyError, AttributeError):
                pass
        names = [s for s in list(STOCKS) if s in RAW]
        todo = [s for s in names if FUND.get(s, {}).get("revenueGrowth") is None]
        count = lambda: sum(FUND.get(s, {}).get("revenueGrowth") is not None for s in names)
        STATE["fund"] = {"done": len(names) - len(todo), "all": len(names), "ok": count()}
        rescore()
        for i, s in enumerate(todo, 1):
            tk, d = yf.Ticker(s + ".BK"), {}
            try:
                info = tk.info or {}
                d = {k: float(info[k]) for k in FUND_KEYS if isinstance(info.get(k), (int, float)) and math.isfinite(info[k])}
            except Exception as e:
                print("ข้อมูลสรุปไม่มา", s, e)
            if any(k not in d for k in FUND_KEYS[:3]):
                try:
                    d = {**from_statements(tk, RAW[s][0][-1][4]), **d}
                except Exception as e:
                    print("งบไม่มา", s, e)
            FUND[s] = d
            STATE["fund"] = {"done": len(names) - len(todo) + i, "all": len(names), "ok": count()}
            if i % 8 == 0 or i == len(todo):
                rescore(only=set(todo[max(0, i - 8):i]))
            time.sleep(.3)
        print("งบการเงิน", count(), "จาก", len(names), "ตัว")
        if todo and count():
            with open(FUND_CACHE, "w", encoding="utf-8") as fh:
                json.dump({"at": time.time(), "data": FUND}, fh)


def fund_worker():
    day = None
    while True:
        while not STATE["stocks"]:
            time.sleep(2)
        if day and day != dt.date.today():
            FUND.clear()
        day = dt.date.today()
        try:
            load_fundamentals()
        except Exception as e:
            print("โหลดงบไม่สำเร็จ:", e)
        time.sleep(1800)


def worker():
    while True:
        try:
            refresh()
            print("อัปเดตแล้ว", STATE["updated"], len(STATE["stocks"]), "ตัว")
        except Exception as e:
            print("โหลดไม่สำเร็จ:", e)
            STATE["message"] = f"โหลดรอบล่าสุดไม่สำเร็จ: {e}"
            if not STATE["stocks"]:
                STATE["status"] = "error"
        time.sleep(REFRESH_MIN * 60 if STATE["status"] == "ok" else 60)


def demo_data():
    rg = random.Random(7)
    catlist, res = list(STOCKS.values()), []
    for n in range(24):
        p, bars, divs, crash = rg.uniform(5, 200), [], [], n in (4, 8, 14, 19)
        vol, drift = rg.uniform(.008, .028), rg.uniform(-.0004, .0009)
        day, payer = dt.date.today() - dt.timedelta(days=5 * 365), rg.random() < .7
        while day <= dt.date.today():
            if day.weekday() < 5:
                o = p * (1 + rg.gauss(0, vol / 3))
                k = len(bars) / 1305
                bias = (.0028 if k < .3 else -.0042 if k < .62 else 0 if k < .86 else .0022 if n != 19 else -.003) if crash else drift
                p = max(.5, p * (1 + rg.gauss(bias, vol)))
                heavy = 2.2 if crash and k > .86 and p > o else 1
                bars.append([day, o, max(o, p) * (1 + rg.random() * vol / 2), min(o, p) * (1 - rg.random() * vol / 2),
                             p, heavy * rg.lognormvariate(15, .5)])
                if payer and day.month in (4, 9) and not any(d.year == day.year and d.month == day.month for d, _ in divs):
                    divs.append((day, p * rg.uniform(.01, .035)))
            day += dt.timedelta(days=1)
        f = {"revenueGrowth": rg.uniform(-.1, .4), "earningsGrowth": rg.uniform(-.2, .4),
             "returnOnEquity": rg.uniform(.03, .25), "trailingPE": rg.uniform(7, 40), "priceToBook": rg.uniform(.5, 5), "debtToEquity": rg.uniform(10, 260)}
        res.append(analyse(f"DEMO{n + 1:02d}", catlist[n * 2], bars, divs, f))
    index = average_index()
    rank(res, index)
    now, fake = time.time(), []
    for i, (scope, title, syms) in enumerate([
        ("ไทย", "DEMO01 กำไรเพิ่มจากไตรมาสก่อน เตรียมจ่ายปันผล", ["DEMO01"]),
        ("ต่างประเทศ", "ราคาน้ำมันโลกปรับขึ้น ตลาดจับตาโอเปก", []),
        ("ไทย", "กนง. นัดประชุมดอกเบี้ย ตลาดรอดูทิศทาง", []),
        ("ต่างประเทศ", "ความต้องการชิป AI เติบโต หนุนดาต้าเซ็นเตอร์", []),
        ("ไทย", "ตัวเลขนักท่องเที่ยวชะลอในช่วงสัปดาห์ล่าสุด", []),
        ("ต่างประเทศ", "ตลาดกังวลภาษีนำเข้ารอบใหม่", ["DEMO12"]),
    ]):
        fake.append({"title": title, "src": "ข่าวสมมติ", "url": "", "at": now - i * 5400, "scope": scope, **tag_news(title), "syms": syms})
    STATE.update(status="ok", message="", stocks=res, missing=[], demo=True, index=index, news=fake, newsAt="ตัวอย่าง",
                 updated=dt.datetime.now().strftime("%d/%m/%Y %H:%M"))


HTML = r"""<!doctype html>
<html lang="th"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ห้องเทรดของจักรกฤษณ์</title>
<meta name="theme-color" content="#1b1a2e"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="ห้องเทรด">
<meta name="claude:search" content="ห้องเทรดหุ้นไทยแบบเกมพิกเซลมุมบน มีเอเจนต์แปดตัวเดินในห้อง กดที่จอเพื่อดูงานของแต่ละตัว แล้วเปิดกราฟแท่งเทียน ข่าว และบทวิเคราะห์ของหุ้น Pixel trading room, stock screener dashboard.">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@400;600;700&display=swap">
<style>
:root{--bg:#1b1a2e;--pan:#28274a;--pan2:#35345f;--ink:#f4efdc;--mut:#b3aed0;--edge:#0d0c1a;--gold:#ffc94d;--up:#5fd68b;--dn:#ff7a70;--sky:#74c8f0}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "Chakra Petch",Tahoma,sans-serif}
main{max-width:1160px;margin:auto;padding:16px}
header{display:flex;flex-wrap:wrap;gap:4px 20px;align-items:baseline;margin-bottom:12px}h1{font-size:24px;margin:0}
#stat{color:var(--mut)}#warn{background:var(--gold);color:#221;padding:8px 12px;margin-bottom:12px;font-weight:600}#warn:empty{display:none}
.room{position:relative;border:4px solid var(--edge);line-height:0}#room{width:100%;image-rendering:pixelated;cursor:pointer}
#bub{position:absolute;transform:translate(-50%,-100%);background:var(--ink);color:#1b1a2e;padding:5px 10px;line-height:1.35;font-size:14px;font-weight:600;max-width:230px;border:3px solid var(--edge);pointer-events:none}
.team{display:grid;grid-template-columns:repeat(8,1fr);gap:6px;margin:12px 0}
button,select,input{font:inherit;color:var(--ink);background:var(--pan);border:3px solid var(--edge);padding:7px 10px;min-width:0}
button{cursor:pointer}button:hover{background:var(--pan2)}button[aria-pressed=true]{background:var(--gold);color:#221;font-weight:700}
.btn{color:var(--ink);background:var(--pan);border:3px solid var(--edge);padding:7px 10px;text-decoration:none}.btn:hover{background:var(--pan2)}.btn[hidden]{display:none}
:focus-visible{outline:3px solid var(--sky);outline-offset:1px}
.box{background:var(--pan);border:4px solid var(--edge);padding:14px;margin-bottom:14px}
.box h2{font-size:19px;margin:0}.box p{margin:2px 0 10px;color:var(--mut)}
.fil{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px}.fil [hidden],#ad[hidden],#mk[hidden],#tab[hidden]{display:none}.fil select{background:var(--bg)}
.scroll{overflow:auto;max-height:430px}table{border-collapse:collapse;width:100%}th{position:sticky;top:0;background:var(--pan);text-align:left;color:var(--mut);font-weight:600}
th,td{padding:7px 10px;border-bottom:2px solid var(--bg);white-space:nowrap}td.w{white-space:normal;min-width:190px}
.n{text-align:right;font-variant-numeric:tabular-nums}tbody tr{cursor:pointer}tbody tr:hover,tbody tr.on{background:var(--pan2)}
td button{border:0;background:none;padding:0;font-weight:700;text-decoration:underline;text-underline-offset:3px}
.up{color:var(--up)}.down{color:var(--dn)}.side,.na{color:var(--mut)}
.g{display:inline-block;width:28px;text-align:center;font-weight:700;color:#1b1a2e}.gA{background:var(--up)}.gB{background:var(--sky)}.gC{background:var(--gold)}.gD{background:var(--dn)}
.top{display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px}#ch{width:100%;display:block;touch-action:pan-y;cursor:crosshair}#ro{display:flex;flex-wrap:wrap;gap:2px 14px;font-size:14px;color:var(--mut);margin:8px 0;min-height:44px;font-variant-numeric:tabular-nums}#ro b{color:var(--ink);font-weight:600}
#tools{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 0}#tools button{padding:4px 9px;font-size:14px;border-width:2px}#tools i{width:8px}.cw{position:relative}#cn{position:absolute;inset:45% 0 auto;text-align:center;color:var(--ink);pointer-events:none}
.chip{display:inline-flex;align-items:center;gap:6px;background:var(--bg);border:2px solid var(--edge);padding:2px 4px 2px 8px;font-size:14px}.chip i{width:10px;height:10px}.chip input{width:58px;padding:2px 4px;border-width:2px;font-size:14px}.chip button{padding:0 8px;border:0;background:none;font-size:18px}.chip[data-off]{opacity:.45}.chip[data-hit]{background:var(--gold);color:#221}.chip[data-hit] button{color:#221}
#ind,#al,#ad{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:8px}#ic{display:contents}#ind select,#ind>button{padding:4px 8px;font-size:14px;border-width:2px}
#mm{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:12px 18px;margin:10px 0 14px}#mm span,#js span{color:var(--mut);font-size:14px}#mm b,#js b{display:block;font-size:20px}#mm em{font-style:normal}.mt{height:8px;background:var(--bg);margin-top:4px}.mt i{display:block;height:100%;background:var(--sky)}
#sec{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:4px 16px}#sec button{display:grid;grid-template-columns:110px 1fr 62px;gap:8px;align-items:center;border:0;background:none;padding:4px 0;text-align:left;font-size:15px}#sec button b{text-align:right}.sb{position:relative;height:12px;background:var(--bg)}.sb i{position:absolute;top:0;bottom:0}
#tc{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px 20px;margin:8px 0 14px}#tc span{display:block;font-size:15px}#tc i{font-style:normal;color:var(--ink)}
#js{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px 16px;margin:10px 0}#jb input{width:92px;padding:3px 6px;border-width:2px}#jb button{text-decoration:none;border:2px solid var(--edge);padding:2px 8px;font-weight:600}#jb tr{cursor:default}.rowb{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
#nav{display:none;position:fixed;left:0;right:0;bottom:0;z-index:5;grid-template-columns:repeat(5,1fr);background:var(--edge);padding:4px 4px calc(4px + env(safe-area-inset-bottom));gap:4px}#nav button{padding:10px 2px;font-size:15px;border:0}
.full{position:fixed;inset:0;z-index:9;margin:0;overflow:auto;display:flex;flex-direction:column}.full .cw{flex:1;min-height:300px}.full #ch{height:100%;position:absolute;inset:0}.full>:not(.top):not(#tools):not(#ind):not(#ro):not(.cw){display:none}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px 16px}.kv b{display:block;font-size:18px}.kv span{color:var(--mut)}
.calc{display:flex;flex-wrap:wrap;gap:10px;align-items:end;margin-top:14px}.calc label{color:var(--mut)}.calc input{display:block;width:130px;background:var(--bg)}
.nw{padding:10px 0;border-bottom:2px solid var(--bg)}.nw a,.nw strong{color:var(--ink);font-weight:600;text-underline-offset:3px}.nw div{color:var(--mut);font-size:14px}
.tk{padding:1px 8px;border-width:2px;font-size:14px;margin:4px 4px 0 0;background:var(--bg)}.say{display:grid;grid-template-columns:96px 1fr;gap:4px 12px;margin:14px 0}.say b{font-weight:700}
dialog{width:min(760px,94vw);max-height:88vh;padding:0;background:#cfc6ab;border:4px solid var(--edge);color:var(--ink)}dialog::backdrop{background:rgba(8,7,18,.75)}
.bar{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:8px 12px;color:#1b1a2e;font-weight:700}.bar button{color:var(--ink)}
.crt{margin:0 12px;background:#0b1a22;border:4px solid var(--edge);padding:14px;overflow:auto;max-height:62vh;background-image:repeating-linear-gradient(#0000 0 2px,rgba(0,0,0,.18) 2px 4px)}
#log{color:#7df0a8;min-height:9.2em;font-size:15px;margin-bottom:10px}.pk{display:flex;gap:12px;align-items:baseline;width:100%;text-align:left;margin-top:6px;background:#12303a}.pk span{color:var(--mut)}.ft{padding:10px 12px}
small{color:var(--mut)}@media(max-width:760px){.team{grid-template-columns:repeat(4,1fr)}.team button{padding:6px 2px}.say{grid-template-columns:72px 1fr}main{padding:10px 10px 76px}.box{padding:12px 10px}#tools,#ind{flex-wrap:nowrap;overflow-x:auto;padding-bottom:6px;scrollbar-width:thin}#tools>*,#ind>*,#ic>*{flex:none}#tools button,#ind>button,#ind select{min-height:40px;padding:6px 12px}.chip{min-height:40px;white-space:nowrap}.chip input,input,select{font-size:16px}.chip button{min-width:32px}#fr button{padding:7px 11px}
#nav{display:grid}td:first-child,th:first-child{position:sticky;left:0;background:var(--pan)}#ro{font-size:13px;gap:0 10px}.full #tools,.full #ind{flex:none}#bub{font-size:12px;max-width:150px;padding:3px 6px}}
</style></head><body><main>
<header><h1>ห้องเทรดของจักรกฤษณ์</h1><span id="stat">กำลังเปิดห้อง</span></header><div id="warn"></div>
<div class="room"><canvas id="room" width="480" height="336" role="img" aria-label="ห้องเทรดมุมบนที่มีเอเจนต์แปดตัว กดที่ตัวหรือจอเพื่อดูงาน"></canvas><div id="bub" hidden></div></div>
<div class="team" id="team"></div>
<dialog id="scr" aria-labelledby="sn"><div class="bar"><span id="sn"></span><button id="sx">ปิด</button></div><div class="crt"><div id="log"></div><div id="picks"></div></div><div class="ft"><button id="sall">เปิดรายการทั้งหมด</button></div></dialog>
<section class="box" id="mk" hidden><h2>ภาพรวมตลาด</h2><div id="mm"></div><b>กลุ่มไหนแรง (ผลตอบแทนเฉลี่ย 1 เดือน)</b><div id="sec" style="margin-top:6px"></div></section>
<section class="box"><h2 id="ttl"></h2><p id="sub"></p>
<div class="fil"><select id="fc" aria-label="หมวดธุรกิจ"></select><select id="ft" aria-label="ประเภทหุ้น"></select><button id="fs" aria-pressed="false">★ ที่ติดตาม</button></div><form id="ad" style="margin:0 0 10px"><input id="as" placeholder="เพิ่มหุ้น เช่น BA" aria-label="ชื่อย่อหุ้นที่จะเพิ่ม" maxlength="12" style="width:170px"><button>เพิ่มหุ้น</button><small id="am"></small></form>
<div class="scroll"><div id="nl"></div><table id="tab"><thead id="th"></thead><tbody id="tb"></tbody></table></div></section>
<section class="box" id="det" hidden><div class="top"><h2 id="dn"></h2><div class="rowb"><a id="sl" class="btn" target="_blank" rel="noopener noreferrer">ดูใน SET ↗</a><button id="sb">☆ ติดตาม</button><div id="fr"></div></div></div>
<div id="tools"><button data-r="1">1 เดือน</button><button data-r="3">3 เดือน</button><button data-r="6">6 เดือน</button><button data-r="12">1 ปี</button><button data-r="0">ทั้งหมด</button><i></i><button data-z="0.7" aria-label="ซูมเข้า">＋</button><button data-z="1.4" aria-label="ซูมออก">－</button><i></i><button data-d="h">เส้นนอน</button><button data-d="t">เส้นเทรนด์</button><button data-d="f">Fibonacci</button><button data-d="a">เตือนราคา</button><button data-u="1">ลบเส้นล่าสุด</button><button data-u="2">ลบเส้นทั้งหมด</button><i></i><button data-t="plan" aria-pressed="false">แสดงแผน</button><button data-t="log">สเกล log</button><button data-full="1" id="fullb">เต็มจอ</button></div>
<div id="ind"><div id="ic"></div><select id="ia" aria-label="เพิ่มอินดิเคเตอร์"></select><button id="ir">ชุดเริ่มต้น</button></div>
<div id="ro"></div><div class="cw"><canvas id="ch" tabindex="0" role="img" aria-label="กราฟแท่งเทียน หมุนล้อเมาส์เพื่อซูม ลากเพื่อเลื่อน"></canvas><div id="cn"></div></div><small id="hint">หมุนล้อเมาส์เพื่อซูม ลากเพื่อดูย้อนหลัง ชี้ที่แท่งเพื่อดูราคา</small>
<div class="kv" id="kv" style="margin-top:12px"></div>
<div class="say" id="say"></div><h2>Elliott Wave</h2><div id="ew" style="margin:6px 0 14px"></div><div id="tn" hidden><h2>เช็กลิสต์พลิกฟื้น</h2><div id="tc"></div></div><h2>ข่าวของหุ้นตัวนี้</h2><div id="sn2" class="scroll" style="max-height:320px"></div>
<h2 style="margin-top:14px">เตือนราคา</h2><div id="al"></div>
<h2 style="margin-top:14px">แผนเทรด</h2><div class="calc"><label>ราคาเข้า<input id="ce" type="number" step="0.01"></label><label>จุดตัดขาดทุน<input id="cs" type="number" step="0.01"></label><label>เป้าขาย<input id="ct" type="number" step="0.01"></label><label>เงินในพอร์ต (บาท)<input id="cp" type="number" min="0" value="100000"></label><label>ยอมเสียต่อไม้ (%)<input id="cr" type="number" min="0" step="0.5" value="1"></label><label>ค่าธรรมเนียมต่อข้าง (%)<input id="cf" type="number" min="0" step="0.01" value="0.17"></label></div><div id="co" style="margin:10px 0"></div>
<div class="rowb"><input id="cw" placeholder="เหตุผลที่เข้า" aria-label="เหตุผลที่เข้า" maxlength="200" style="flex:1;min-width:180px;background:var(--bg)"><button id="cb">บันทึกลงสมุดเทรด</button></div></section>
<section class="box" id="jr"><h2>สมุดเทรด</h2><p>จดเอง ไม่ได้ส่งคำสั่งซื้อขาย 1R คือเงินที่ยอมเสียต่อไม้ เก็บไว้ในเบราว์เซอร์นี้เท่านั้น</p><div id="js"></div><div class="scroll"><table><thead><tr><th>วันที่</th><th>หุ้น</th><th class="n">เข้า</th><th class="n">ตัด</th><th class="n">เป้า</th><th class="n">จำนวน</th><th class="n">ราคาขาย</th><th class="n">ผล</th><th>เหตุผล</th><th></th></tr></thead><tbody id="jb"></tbody></table></div><div style="margin-top:10px"><button id="jc">คัดลอกเป็น CSV</button></div></section>
<small>ทีมในห้องทำงานด้วยสูตรและคำสำคัญที่ตั้งไว้ ไม่ได้ใช้โมเดลภาษา โทนข่าวดูจากคำในพาดหัวจึงผิดได้ ใช้คัดกรองเท่านั้น ไม่ใช่คำแนะนำซื้อขาย เช็กราคาสดในแอปโบรกก่อนส่งคำสั่งทุกครั้ง</small>
</main><nav id="nav" aria-label="ไปที่ส่วนต่างๆ"><button data-g="top">ห้อง</button><button data-g="mk">ตลาด</button><button data-g="ttl">หุ้น</button><button data-g="det">กราฟ</button><button data-g="jr">สมุด</button></nav><script>
const CLOUD=/*CLOUD*/false,$=i=>document.getElementById(i),TH={up:'▲ ขึ้น',down:'▼ ลง',side:'– ทรงตัว',na:'ข้อมูลน้อย'};
let D={stocks:[]},cur=0,sel=null,onlyStar=false,snews={},frame='D';
const f=(x,n=2)=>x==null?'–':Number(x).toLocaleString('th-TH',{minimumFractionDigits:n,maximumFractionDigits:n});
const z=a=>a?f(a[0])+' – '+f(a[1]):'–',by=k=>(a,b)=>(b[k]??-1)-(a[k]??-1);
const T=(s,k)=>`<span class="${s.trend[k]}">${TH[s.trend[k]]}</span>`,ups=s=>Object.values(s.trend).filter(x=>x=='up').length;
const A=[
{n:'สเกาต์',j:'สแกนหุ้น',c:'#74c8f0',d:'หาหุ้นที่มีความเคลื่อนไหวผิดปกติวันนี้',sort:(a,b)=>b.signals.length-a.signals.length||b.vr-a.vr,h:['สัญญาณ','RS','ห่างจุดสูงสุดปี','วอลุ่ม','RSI'],r:s=>[['w',s.signals.join(', ')||'ปกติ'],['n',s.rs??'–'],['n',f(s.off,1)+'%'],['n',f(s.vr,1)+' เท่า'],['n',f(s.rsi,0)]],say:l=>{const n=l.filter(s=>s.signals.length).length;return `เจอ ${n} ตัวน่าสนใจ`}},
{n:'ซอร์ต',j:'แยกประเภท',c:'#c79bf2',d:'แบ่งเป็นหุ้นเติบโต ปันผล เก็งกำไร และแยกตามธุรกิจ',sort:(a,b)=>a.cats[0].localeCompare(b.cats[0],'th')||a.sym.localeCompare(b.sym),h:['ประเภท','หมวด','รายได้โต','P/E','P/BV'],r:s=>[['',s.types.join(', ')],['',s.cats.join(', ')],['n',s.rg==null?'–':f(s.rg,1)+'%'],['n',f(s.pe,1)],['n',f(s.pbv)]],say:l=>['เติบโต','ปันผล','เก็งกำไร'].map(t=>t+' '+l.filter(s=>s.types.includes(t)).length).join(' / ')},
{n:'แฟลช',j:'สายเก็งกำไร',c:'#ff7a70',d:'ให้คะแนนจากเทรนด์ โมเมนตัม วอลุ่ม และ OBV',sort:by('spec'),h:['คะแนน','โซนแรงซื้อ','โซนแรงขาย','จุดตัดขาดทุน'],r:s=>[['n',s.spec],['n',z(s.demand)],['n',z(s.supply)],['n',f(s.stop)]],say:l=>`เด่นสุด ${l[0].sym} ${l[0].spec} คะแนน`},
{n:'ป้าปัน',j:'สายปันผล',c:'#5fd68b',d:'ให้คะแนนจากปันผล 12 เดือน ความสม่ำเสมอ 5 ปี และความนิ่งของราคา',sort:by('div'),h:['คะแนน','ปันผล/ปี','จ่ายกี่ปีใน 5','แกว่ง/วัน'],r:s=>[['n',s.div],['n',f(s.dy,1)+'%'],['n',s.divYears],['n',f(s.atrp,1)+'%']],say:l=>`${l[0].sym} ปันผล ${f(l[0].dy,1)}%`},
{n:'ชาร์ต',j:'วัน สัปดาห์ เดือน',c:'#ff9ecb',d:'ดูเทรนด์สามกรอบเวลา ยิ่งตรงกันยิ่งชัด',sort:(a,b)=>ups(b)-ups(a)||b.total-a.total,h:['รายวัน','รายสัปดาห์','รายเดือน','Elliott วัน','Elliott สัปดาห์'],r:s=>[['',T(s,'D')],['',T(s,'W')],['',T(s,'M')],['',EW(s.ew.D)],['',EW(s.ew.W)]],say:l=>`ขึ้นครบสามกรอบ ${l.filter(s=>ups(s)==3).length} ตัว`},
{n:'หัวหน้า',j:'ตัดเกรด',c:'#ffc94d',d:'รวมผลจากทุกคน แล้วบอกว่าแต่ละตัวเข้ากับการลงทุนแบบไหน RS คือความแรง 3 เดือนเทียบทุกตัวในลิสต์ 99 คือแรงสุด',sort:by('total'),h:['เกรด','เหมาะกับสาย','คะแนนรวม','RS','เก็งกำไร','ปันผล','เติบโต'],r:s=>[['',`<span class="g g${s.grade}">${s.grade}</span>`],['',s.style],['n',s.total],['n',s.rs??'–'],['n',s.spec],['n',s.div],['n',s.grow==null?'ไม่มีข้อมูล':s.grow+(s.growP?' (จากราคา)':'')]],say:l=>`เกรด A มี ${l.filter(s=>s.grade=='A').length} ตัว`},
{n:'นักข่าว',j:'ข่าวไทยและโลก',c:'#ff9f45',d:'อ่านพาดหัวข่าวไทยและต่างประเทศ แล้วโยงว่าเกี่ยวกับหุ้นตัวไหน เพราะอะไร',sort:(a,b)=>rel(b).length-rel(a).length,h:[],r:s=>[],say:l=>D.news&&D.news.length?`ข่าว ${D.news.length} หัวข้อ โยงถึงหุ้น ${l.filter(s=>rel(s).length).length} ตัว`:'กำลังหาข่าว'},
{n:'ฟีนิกซ์',j:'หุ้นพลิกฟื้น',c:'#4fd0c0',d:'หาหุ้นที่เคยขึ้นสูงแล้วตกจากยอด 50% ขึ้นไป แล้วดูว่ากราฟหยุดลงหรือยัง มีวอลุ่มซื้อเข้ามาไหม และพื้นฐานยังดีหรือเปล่า',only:s=>!!s.turn,sort:(a,b)=>(b.turn?b.turn.score:-1)-(a.turn?a.turn.score:-1),h:['คะแนน','สรุป','ขั้นตอน','ต่ำกว่ายอด','เคยตกสุด','วอลุ่มขึ้น/ลง','พื้นฐาน','P/BV'],r:s=>{const t=s.turn||{};return[['n',t.score??'–'],['',`<span class="${t.verdict=='น่าศึกษาต่อ'?'up':t.verdict=='อย่าเพิ่ง'?'down':''}">${t.verdict||'–'}</span>`],['',t.stage||'–'],['n','-'+f(t.now,0)+'%'],['n','-'+f(t.drop,0)+'%'],['n',f(t.ratio,1)+' เท่า'],['',t.fund||'–'],['n',f(s.pbv)]]},say:l=>{const t=l.filter(s=>s.turn);return `ตกหนัก ${t.length} ตัว เริ่มกลับตัว ${t.filter(s=>s.turn.stage=='เริ่มกลับตัว').length}`}}];
const EW=w=>w?`${w.dir=='up'?'ขาขึ้น':'ขาลง'} คลื่น ${w.wave}${w.sure?'':' (รอยืนยัน)'}`:'นับไม่ได้';
const E=x=>String(x).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const rel=s=>(D.news||[]).filter(n=>n.syms.includes(s.sym)||n.cats.some(c=>s.cats.includes(c)));
const newsRow=(n,tags)=>{const hit=D.stocks.filter(s=>n.syms.includes(s.sym)),more=D.stocks.filter(s=>!n.syms.includes(s.sym)&&n.cats.some(c=>s.cats.includes(c))).slice(0,8);
return `<div class="nw">${n.url?`<a href="${E(n.url)}" target="_blank" rel="noopener noreferrer">${E(n.title)}</a>`:`<strong>${E(n.title)}</strong>`}<div>${n.scope} · ${E(n.src)} · ${new Date(n.at*1000).toLocaleString('th-TH',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})} · <span class="${n.tone=='บวก'?'up':n.tone=='ลบ'?'down':''}">โทน${n.tone}</span></div>${n.why?`<div>เกี่ยวเพราะ: ${E(n.why)}</div>`:''}${tags?(hit.length?`<div>ชื่ออยู่ในข่าว ${hit.map(s=>`<button class="tk" data-s="${s.sym}">${s.sym}</button>`).join('')}</div>`:'')+(more.length?`<div>อยู่ในกลุ่มที่เกี่ยว ${more.map(s=>`<button class="tk" data-s="${s.sym}">${s.sym}</button>`).join('')}</div>`:''):''}</div>`};
const noNews=()=>`<p>${E(D.newsErr||'กำลังโหลดข่าว')}</p>`;
cur=5;
$('team').innerHTML=A.map((a,i)=>`<button data-i="${i}" style="border-top-color:${a.c}">${a.n}<br><small style="color:inherit">${a.j}</small></button>`).join('');
$('team').onclick=e=>{const b=e.target.closest('button');if(b)pick(+b.dataset.i)};
$('nav').onclick=e=>{const k=e.target.dataset.g;if(k=='top')scrollTo(0,0);else if(k)$(k).scrollIntoView()};
function go(sym){sel=sym;if(cur==7)frame='W';list();detail(true);if($('scr').open)$('scr').close();$('det').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth'})}
function pick(i){cur=i;talk=i;talkT=0;list()}
function opts(el,label,key){const o=el.value,v=[...new Set(D.stocks.flatMap(s=>s[key]))].sort((a,b)=>a.localeCompare(b,'th'));el.innerHTML=`<option value="">${label}</option>`+v.map(x=>`<option>${x}</option>`).join('');el.value=v.includes(o)?o:''}
function list(){const a=A[cur];[...$('team').children].forEach((b,i)=>b.setAttribute('aria-pressed',i==cur));
$('ttl').textContent=a.n+': '+a.j;$('sub').textContent=a.d;const nw=cur==6;$('tab').hidden=nw;$('nl').hidden=!nw;if(nw)$('nl').innerHTML=(D.news||[]).filter(n=>{const c=$('fc').value;return !c||n.cats.includes(c)||D.stocks.some(s=>n.syms.includes(s.sym)&&s.cats.includes(c))}).map(n=>newsRow(n,1)).join('')||noNews();$('ft').hidden=nw;
$('th').innerHTML='<tr><th>หุ้น</th><th class="n">ราคา</th><th class="n">วันนี้</th>'+a.h.map((h,i)=>`<th class="${D.stocks[0]&&a.r(D.stocks[0])[i][0]=='n'?'n':''}">${h}</th>`).join('')+'</tr>';
const l=D.stocks.filter(s=>(!$('fc').value||s.cats.includes($('fc').value))&&(!$('ft').value||s.types.includes($('ft').value))&&(!onlyStar||star.includes(s.sym))&&(!a.only||a.only(s))).sort(a.sort);
$('tb').innerHTML=l.map(s=>`<tr data-s="${s.sym}" class="${s.sym==sel?'on':''}"><td><button>${s.sym}</button>${star.includes(s.sym)?' ★':''}</td><td class="n">${f(s.price)}</td><td class="n ${s.chg>0?'up':s.chg<0?'down':''}">${s.chg>0?'+':''}${f(s.chg)}%</td>${a.r(s).map(c=>`<td class="${c[0]}">${c[1]}</td>`).join('')}</tr>`).join('')||`<tr><td colspan="9">${D.stocks.length?'ไม่มีหุ้นตรงตัวกรองนี้':'รอข้อมูลจาก Yahoo'}</td></tr>`}
$('fc').onchange=$('ft').onchange=list;$('fs').onclick=()=>{onlyStar=!onlyStar;$('fs').setAttribute('aria-pressed',onlyStar);list()};
$('tb').onclick=$('nl').onclick=$('picks').onclick=e=>{const r=e.target.closest('[data-s]');if(r)go(r.dataset.s)};
// จอคอมของแต่ละเอเจนต์
let sc=0,logI=0,logT;
const W1=[s=>`${s.sym} วอลุ่ม ${f(s.vr,1)} เท่า RSI ${f(s.rsi,0)} > ${s.signals[0]||'ปกติ'}`,s=>`${s.sym} หมวด ${s.cats.join('/')} > ${s.types.join(', ')}`,s=>`${s.sym} เก็งกำไร ${s.spec}/100 จุดตัด ${f(s.stop)}`,s=>`${s.sym} ปันผล ${f(s.dy,1)}% จ่าย ${s.divYears} ใน 5 ปี > ${s.div}/100`,s=>`${s.sym} วัน${TH[s.trend.D]} สัปดาห์${TH[s.trend.W]} เดือน${TH[s.trend.M]}`,s=>`${s.sym} รวม ${s.total} > เกรด ${s.grade} สาย${s.style}`,s=>`${s.sym} ข่าวเกี่ยวข้อง ${rel(s).length} หัวข้อ`,s=>`${s.sym} ต่ำกว่ายอด ${f(s.turn.now,0)}% ${s.turn.stage} วอลุ่มขึ้น/ลง ${f(s.turn.ratio,1)} > ${s.turn.score}/100 ${s.turn.verdict}`];
function screen(i){sc=i;pick(i);const a=A[i],l=D.stocks.filter(s=>!a.only||a.only(s)).sort(a.sort);$('sn').textContent=`จอของ${a.n}: ${a.j}`;logI=0;clearInterval(logT);$('log').innerHTML='';
const tick=()=>{if(!l.length){$('log').textContent=D.stocks.length?'> ตอนนี้ไม่มีหุ้นเข้าเงื่อนไข':'> รอข้อมูลราคา';return}const e=document.createElement('div');e.textContent='> '+W1[i](l[logI++%l.length]);$('log').append(e);while($('log').children.length>6)$('log').firstChild.remove()};
for(let k=0;k<6;k++)tick();if(!still)logT=setInterval(tick,900);
$('picks').innerHTML=i==6?((D.news||[]).slice(0,6).map(n=>newsRow(n,1)).join('')||noNews()):'<b>ตัวที่แนะนำให้ดูต่อ</b>'+l.slice(0,5).map(s=>`<button class="pk" data-s="${s.sym}"><b>${s.sym}</b> ${f(s.price)} <span>${E(W1[i](s).slice(s.sym.length+1))}</span></button>`).join('');
if(!$('scr').open)$('scr').showModal()}
$('scr').onclose=()=>clearInterval(logT);$('sx').onclick=()=>$('scr').close();$('sall').onclick=()=>{$('scr').close();$('ttl').scrollIntoView()};
function words(s){const n=rel(s),dn=n.filter(x=>x.syms.includes(s.sym)).length,t=k=>n.filter(x=>x.tone==k).length;return [
s.signals.length?'พบสัญญาณ: '+s.signals.join(', '):'วันนี้ไม่มีความเคลื่อนไหวผิดปกติ',
`จัดเป็นหุ้น${s.types.join(', ')} ในหมวด${s.cats.join(', ')}`,
`${s.spec}/100 ${s.demand?'โซนแรงซื้อใกล้สุด '+z(s.demand):'ไม่มีโซนแรงซื้อใต้ราคาใน 1 ปี'} ถ้าหลุด ${f(s.stop)} ถือว่าผิดแผน`,
s.dy>0?`${s.div}/100 ปันผล ${f(s.dy,1)}% จ่าย ${s.divYears} ใน 5 ปีล่าสุด`:'ไม่พบการจ่ายปันผลใน 12 เดือน',
`รายวัน ${TH[s.trend.D]}, รายสัปดาห์ ${TH[s.trend.W]}, รายเดือน ${TH[s.trend.M]}`,
`เกรด ${s.grade} (${s.total}) เข้ากับสาย${s.style}มากที่สุด`,
n.length?`ข่าวเกี่ยวข้อง ${n.length} หัวข้อ ระบุชื่อตรง ${dn} โทนบวก ${t('บวก')} โทนลบ ${t('ลบ')} (ไม่นำไปคิดเกรด)`:'ยังไม่มีข่าวที่โยงถึงตัวนี้',s.turn?`${s.turn.verdict} ${s.turn.score}/100 เคยถึง ${f(s.turn.peak)} ตอนนี้ต่ำกว่ายอด ${f(s.turn.now,0)}% (${s.turn.stage}) ถ้าหลุดจุดต่ำเดิม ${f(s.turn.low)} ถือว่ายังไม่ฟื้น`:'ไม่เข้าเงื่อนไขหุ้นพลิกฟื้น (ไม่ได้ตกจากยอดถึง 50% หรือขึ้นกลับมามากแล้ว)']}
async function stockNews(s){const own=(D.news||[]).filter(n=>n.syms.includes(s.sym)),grp=rel(s).filter(n=>!own.includes(n)).slice(0,6);
const show=(a,m)=>{if(sel==s.sym)$('sn2').innerHTML=(m?`<p>${E(m)}</p>`:'')+([...a,...grp].map(n=>newsRow(n)).join('')||'<p>ไม่พบข่าวที่เกี่ยวข้อง</p>')};
if(CLOUD){show(own);$('sn2').insertAdjacentHTML('beforeend',`<p><a style="color:var(--sky)" target="_blank" rel="noopener noreferrer" href="https://news.google.com/search?hl=th&gl=TH&ceid=TH:th&q=${encodeURIComponent(s.sym+' หุ้น')}">ค้นข่าว ${E(s.sym)} เพิ่มใน Google News</a></p>`);return}if(D.demo){show(own);return}if(snews[s.sym]){show(snews[s.sym]);return}show(own,'กำลังหาข่าวเพิ่ม');
try{const j=await(await fetch('/api/news?s='+encodeURIComponent(s.sym))).json();if(j.error){show(own,'หาข่าวเพิ่มไม่สำเร็จ');return}const seen=new Set(own.map(n=>n.title));snews[s.sym]=[...own,...j.items.filter(n=>!seen.has(n.title))];show(snews[s.sym])}catch(e){show(own,'หาข่าวเพิ่มไม่สำเร็จ')}}
$('fr').innerHTML=[['15','15 นาที'],['60','1 ชม.'],['D','วัน'],['W','สัปดาห์'],['M','เดือน']].map(x=>`<button data-f="${x[0]}">${x[1]}</button>`).join(' ');
$('fr').onclick=e=>{if(e.target.dataset.f){frame=e.target.dataset.f;detail()}};
function detail(reset){const s=D.stocks.find(x=>x.sym==sel);if(!s)return;$('det').hidden=false;
[...$('fr').children].forEach(b=>b.hidden=!!D.demo&&+b.dataset.f>0);$('dn').innerHTML=`${s.sym} ${f(s.price)} <span class="g g${s.grade}">${s.grade}</span>`;[...$('fr').children].forEach(b=>b.setAttribute('aria-pressed',b.dataset.f==frame));
$('kv').innerHTML=[['สาย',s.style],['โซนแรงซื้อ',z(s.demand)],['โซนแรงขาย',z(s.supply)],['ปันผล 12 เดือน',f(s.dy,1)+'%'],['รายได้โต',s.rg==null?'ไม่มีงบ':(s.rg>0?'+':'')+f(s.rg,1)+'%'],['P/E',f(s.pe,1)],['P/BV',f(s.pbv)],['RS (1–99)',s.rs??'–'],['3 เดือน เทียบตลาด',s.vsSet==null?'–':(s.vsSet>0?'+':'')+f(s.vsSet,1)+'%'],['ห่างจุดสูงสุดปี',f(s.off,1)+'%'],['OBV 20 วัน',s.obvUp?'ขึ้น':'ลง'],['แท่งล่าสุด',s.date]].map(x=>`<div><span>${x[0]}</span><b>${x[1]}</b></div>`).join('');
$('sl').hidden=!!D.demo;$('sl').href='https://www.set.or.th/th/market/product/stock/quote/'+encodeURIComponent(s.sym)+'/price';
$('ew').innerHTML=[['D','รายวัน'],['W','รายสัปดาห์']].map(([k,n])=>{const w=s.ew[k];if(!w)return `<div><b>${n}</b> ยังนับไม่ได้ ไม่มีรูปแบบที่ผ่านกฎ</div>`;const dn=w.dir=='down',cor='24ABC'.includes(w.wave);return `<div><b>${n}: ${EW(w)}</b> ${cor?'(ช่วงพักหรือปรับฐาน)':'(ช่วงวิ่งตามทิศหลัก)'} ${w.target?`เป้าตามสัดส่วน ${f(w.target)}${(['4','A','C'].includes(w.wave)!=dn?s.price<=w.target:s.price>=w.target)?' (ถึงแล้ว)':''} `:''}${w.wave=='A'||w.wave=='B'||w.wave=='C'?(dn?'ถ้าลงต่ำกว่า ':'ถ้าขึ้นเกิน '):(dn?'ถ้าขึ้นเกิน ':'ถ้าหลุด ')}${f(w.stop)} แปลว่านับผิด · เข้าสัดส่วนฟีโบ ${w.fib[0]} จาก ${w.fib[1]} ข้อ</div>`}).join('')+'<small>เป็นการนับแบบหนึ่งที่ไม่ผิดกฎ คนอื่นอาจนับต่างได้ และเลขคลื่นเปลี่ยนได้เมื่อมีแท่งใหม่ ไม่นำไปคิดเกรด A–D</small>';
$('tn').hidden=!s.turn;if(s.turn)$('tc').innerHTML=['กราฟ','วอลุ่ม','พื้นฐาน'].map(g=>{const c=s.turn.checks.filter(x=>x[0]==g),k=c.reduce((a,x)=>a+(x[2]?x[3]:0),0),m=c.reduce((a,x)=>a+x[3],0);return `<div><b>${g} ${k}/${m}</b>${c.map(x=>`<span class="${x[2]==null?'side':x[2]?'up':'down'}">${x[2]==null?'ไม่มีข้อมูล':x[2]?'✓':'✗'} <i>${E(x[1])}</i></span>`).join('')}${g=='พื้นฐาน'?`<span>สรุป: ${s.turn.fund}${s.turn.de!=null?` หนี้ต่อทุน ${f(s.turn.de,1)} เท่า`:''}</span>`:''}</div>`}).join('');
$('say').innerHTML=words(s).map((w,i)=>`<b style="color:${A[i].c}">${A[i].n}</b><span>${E(w)}</span>`).join('');
if(reset){setPlan(s);stockNews(s);if(CH.tool)tool(CH.tool)}starB();chips();calc();chart(s)}
// ---- ที่เก็บข้อมูลในเบราว์เซอร์นี้ (ติดตาม เส้นที่วาด เตือนราคา สมุดเทรด)
const mem={},ST={get(k,d){try{const v=localStorage.getItem('room.'+k);return v?JSON.parse(v):d}catch(e){return k in mem?mem[k]:d}},set(k,v){mem[k]=v;try{localStorage.setItem('room.'+k,JSON.stringify(v))}catch(e){}}};
let star=ST.get('star',[]),lines=ST.get('lines',{}),alerts=ST.get('alerts',[]),trades=ST.get('trades',[]);
// ---- สูตรอินดิเคเตอร์
const smaA=(a,n)=>{let s=0,k=0;return a.map((x,i)=>{if(x==null)return null;s+=x;k++;if(k>n)s-=a[i-n];return k>=n?s/n:null})};
const emaA=(a,n)=>{let e=null,k=0,s=0;return a.map(x=>{if(x==null)return null;k++;if(k<n){s+=x;return null}if(k==n){s+=x;return e=s/n}return e=x*2/(n+1)+e*(1-2/(n+1))})};
const wil=(a,n)=>{let e=null,k=0,s=0;return a.map(x=>{if(x==null)return null;k++;if(k<n){s+=x;return null}if(k==n){s+=x;return e=s/n}return e=(e*(n-1)+x)/n})};
const roll=(a,n,fn)=>a.map((_,i)=>i<n-1?null:fn(...a.slice(i-n+1,i+1)));
const trA=F=>F.c.map((_,i)=>i?Math.max(F.h[i]-F.l[i],Math.abs(F.h[i]-F.c[i-1]),Math.abs(F.l[i]-F.c[i-1])):F.h[i]-F.l[i]);
const zip=(a,b,fn)=>a.map((x,i)=>x==null||b[i]==null?null:fn(x,b[i]));
const DEF={
ema:{n:'EMA',p:20,over:1,f:(F,p)=>[emaA(F.c,p)]},sma:{n:'MA',p:50,over:1,f:(F,p)=>[smaA(F.c,p)]},
bb:{n:'Bollinger',p:20,over:1,f:(F,p)=>{const m=smaA(F.c,p),sd=F.c.map((_,i)=>i<p-1?null:Math.sqrt(F.c.slice(i-p+1,i+1).reduce((s,x)=>s+(x-m[i])**2,0)/p));return[zip(m,sd,(a,b)=>a+2*b),m,zip(m,sd,(a,b)=>a-2*b)]}},
don:{n:'Donchian',p:20,over:1,f:(F,p)=>[roll(F.h,p,Math.max),roll(F.l,p,Math.min)]},
st:{n:'Supertrend',p:10,over:1,f:(F,p)=>{const a=wil(trA(F),p),u=[],d=[];let U,L,up=true;F.c.forEach((c,i)=>{if(a[i]==null){u.push(null);d.push(null);return}const m=(F.h[i]+F.l[i])/2,bu=m+3*a[i],bl=m-3*a[i],q=F.c[i-1];if(U==null){U=bu;L=bl;up=c>=m}else{const pU=U,pL=L;U=bu<pU||q>pU?bu:pU;L=bl>pL||q<pL?bl:pL;up=up?c>=L:c>U}u.push(up?L:null);d.push(up?null:U)});return[u,d]},cs:['#5fd68b','#ff7a70'],gap:1},
vwap:{n:'VWAP รายวัน',over:1,intra:1,f:F=>{let d,a=0,b=0;return[F.c.map((c,i)=>{const k=F.t[i].slice(0,10);if(k!=d){d=k;a=b=0}a+=(F.h[i]+F.l[i]+c)/3*F.v[i];b+=F.v[i];return b?a/b:null})]}},
vol:{n:'วอลุ่ม',mark:1},zone:{n:'โซนซื้อขาย',mark:1},ew:{n:'Elliott Wave',mark:1,day:1},
rsi:{n:'RSI',p:14,r:[0,100],g:[30,70],f:(F,p)=>{const d=F.c.map((x,i)=>i?x-F.c[i-1]:null),u=wil(d.map(x=>x==null?null:Math.max(x,0)),p),w=wil(d.map(x=>x==null?null:Math.max(-x,0)),p);return[zip(u,w,(a,b)=>a+b==0?50:100*a/(a+b))]}},
macd:{n:'MACD',f:F=>{const m=zip(emaA(F.c,12),emaA(F.c,26),(a,b)=>a-b);return[m,emaA(m,9)]},cs:['#74c8f0','#ff9f45'],hist:1,dg:3},
obv:{n:'OBV',f:F=>{let o=0;return[F.c.map((c,i)=>i?o+=c>F.c[i-1]?F.v[i]:c<F.c[i-1]?-F.v[i]:0:0)]},big:1},
sto:{n:'Stochastic',p:14,r:[0,100],g:[20,80],f:(F,p)=>{const h=roll(F.h,p,Math.max),l=roll(F.l,p,Math.min),k=smaA(F.c.map((c,i)=>h[i]==null?null:h[i]==l[i]?50:100*(c-l[i])/(h[i]-l[i])),3);return[k,smaA(k,3)]},cs:['#74c8f0','#ff9f45']},
adx:{n:'ADX',p:14,g:[25],f:(F,p)=>{const P=F.c.map((_,i)=>{if(!i)return null;const u=F.h[i]-F.h[i-1],d=F.l[i-1]-F.l[i];return u>d&&u>0?u:0}),M=F.c.map((_,i)=>{if(!i)return null;const u=F.h[i]-F.h[i-1],d=F.l[i-1]-F.l[i];return d>u&&d>0?d:0}),t=wil(trA(F).map((x,i)=>i?x:null),p),a=zip(wil(P,p),t,(x,y)=>y?100*x/y:0),b=zip(wil(M,p),t,(x,y)=>y?100*x/y:0);return[wil(zip(a,b,(x,y)=>x+y?100*Math.abs(x-y)/(x+y):0),p),a,b]},cs:['#f4efdc','#5fd68b','#ff7a70']},
atr:{n:'ATR',p:14,f:(F,p)=>[wil(trA(F),p)]},
rs:{n:'แรงกว่าตลาด (RS)',day:1,f:F=>{const X=D.index;if(!X)return[F.c.map(()=>null)];let j=0,b=null;return[F.c.map((c,i)=>{const nx=F.t[i+1]||'9';while(j<X.t.length&&X.t[j]<nx)j++;const v=j?X.c[j-1]:null;if(v==null||X.t[0]>F.t[i])return null;b=b??c/v;return c/v/b*100})]}}};
const COL=['#f4efdc','#ffc94d','#74c8f0','#ff9ecb','#c79bf2','#ff9f45','#8be0a4','#e0605a'],STD=()=>[['ema',20],['sma',50],['sma',200],['vol'],['zone'],['ew'],['rsi',14],['macd']].map(([k,p],i)=>({k,p,c:COL[i%8]}));
const CH={data:{},key:'',n:130,end:0,hover:null,ind:ST.get('ind',null)||STD(),log:ST.get('log',0),plan:0,tool:null,pt:null},cv=$('ch');
const val=(F,d)=>{const k=d.k+(d.p||'')+(d.k=='rs'?D.updated:'');F.m=F.m||{};return F.m[k]=F.m[k]||DEF[d.k].f(F,d.p)};
const okF=d=>{const f=DEF[d.k],i=+frame>0;return!(f.intra&&!i||f.day&&i)};
const TM=['ม.ค.','ก.พ.','มี.ค.','เม.ย.','พ.ค.','มิ.ย.','ก.ค.','ส.ค.','ก.ย.','ต.ค.','พ.ย.','ธ.ค.'];
const day=(t,full)=>{const d=+t.slice(8,10)+' '+TM[+t.slice(5,7)-1]+(full?' '+t.slice(0,4):'');return t.length>10?d+' '+t.slice(11,16):d};
const big=v=>{const a=Math.abs(v);return a>=1e9?f(v/1e9)+'B':a>=1e6?f(v/1e6)+'M':a>=1e3?f(v/1e3,1)+'K':f(v,0)};
async function chart(s){const k=s.sym+frame,box=CH.data[k];if(CH.key!=k){CH.key=k;CH.end=0;CH.hover=null;CH.pt=null;CH.n=s.turn&&frame=='W'?600:cv.clientWidth<600?60:130}
$('cn').textContent='';if(box&&box.at==D.updated){draw();return}if(!box)draw();
try{let F;if(D.charts)F=D.charts[s.sym][frame];else if(CLOUD){$('cn').textContent=box?'':'กำลังโหลดกราฟ';const j=await(await fetch(`chart/${encodeURIComponent(s.sym)}.json?${D.rev}`)).json();F=j[frame]||{error:1}}else{$('cn').textContent=box?'':'กำลังโหลดกราฟ';const r=await fetch(`/api/chart?s=${encodeURIComponent(s.sym)}&f=${frame}`);F=await r.json()}
if(F.error||!F.c||!F.c.length)throw 0;F.at=D.updated;CH.data[k]=F;if(CH.key==k){$('cn').textContent='';draw()}}catch(e){if(CH.key==k)$('cn').textContent=box?'':'โหลดกราฟนี้ไม่ได้ ลองกดอีกครั้ง'}}
function lim(F){const N=F.c.length;CH.n=Math.round(Math.max(Math.min(15,N),Math.min(N,CH.n)));CH.end=Math.max(0,Math.min(N-CH.n,CH.end))}
const plan=()=>({e:+$('ce').value,s:+$('cs').value,t:+$('ct').value});
function draw(){const s=D.stocks.find(x=>x.sym==sel),F=CH.data[CH.key],ds=CH.ind.filter(okF),sub=ds.filter(d=>!DEF[d.k].over&&!DEF[d.k].mark);
if(!$('det').classList.contains('full'))cv.style.height=(innerWidth<760?330:430)+sub.length*(innerWidth<760?82:105)+'px';else cv.style.height='';
const W=cv.clientWidth,H=cv.clientHeight,q=devicePixelRatio||1;if(!W)return;cv.width=W*q;cv.height=H*q;const x=cv.getContext('2d');x.scale(q,q);x.fillStyle='#14131f';x.fillRect(0,0,W,H);if(!F||!s)return;lim(F);
const m=CH.n,e=F.c.length-Math.round(CH.end),b=e-m,ax=W<600?54:66,pw=W-ax,bw=pw/m,X=i=>(i-b+.5)*bw,sm=W<600?11:12.5;x.font=`${sm}px "Chakra Petch",Tahoma,sans-serif`;x.textBaseline='middle';
const has=k=>ds.some(d=>d.k==k),foot=22,sh=sub.length?Math.min((H-foot)*.62/sub.length,W<600?82:Math.max(80,(H-foot)*.16)):0,ph=Math.round(H-foot-sh*sub.length);
let mx=-1/0,mn=1/0;for(let i=b;i<e;i++){mx=Math.max(mx,F.h[i]);mn=Math.min(mn,F.l[i])}ds.filter(d=>['bb','don'].includes(d.k)).forEach(d=>val(F,d).forEach(a=>{for(let i=b;i<e;i++)if(a[i]!=null){mx=Math.max(mx,a[i]);mn=Math.min(mn,a[i])}}));
if(CH.plan){const p=plan();[p.e,p.s,p.t].forEach(v=>{if(v>0&&v<mx*1.6&&v>mn*.5){mx=Math.max(mx,v);mn=Math.min(mn,v)}})}
const lg=CH.log&&mn>0,T=v=>lg?Math.log(v):v,U=v=>lg?Math.exp(v):v,top=8;let a1=T(mx),a0=T(mn);const pad=(a1-a0)*.06||.02;a1+=pad;a0-=pad*(has('vol')?2.6:1);const Y=p=>top+(a1-T(p))/(a1-a0)*(ph-top),IV=y=>U(a1-(y-top)/(ph-top)*(a1-a0));mx=U(a1);mn=U(a0);
const raw=(mx-mn)/(ph/48),mag=10**Math.floor(Math.log10(raw)),stp=[1,2,2.5,5,10].map(k=>k*mag).find(k=>k>=raw);let ly=1e9;for(let p=Math.ceil(mn/stp)*stp;p<mx;p+=stp){if(ly-Y(p)<18)continue;ly=Y(p);x.fillStyle='#272640';x.fillRect(0,Math.round(ly),pw,1);x.fillStyle='#b3aed0';x.fillText(f(p),pw+6,ly)}
let lx=-99;const qr=t=>t.slice(0,4)+Math.floor((+t.slice(5,7)-1)/3),unit=t=>t.length>10?t.slice(0,10):frame=='D'&&m<=160?t.slice(0,7):frame=='D'&&m<=420||frame=='W'&&m<=110?qr(t):t.slice(0,4);
for(let i=Math.max(1,b);i<e;i++)if(unit(F.t[i])!=unit(F.t[i-1])&&X(i)-lx>62&&X(i)<pw-34){lx=X(i);x.fillStyle='#272640';x.fillRect(Math.round(lx),0,1,H-foot);x.fillStyle='#b3aed0';const t=F.t[i];x.textAlign='center';x.fillText(t.length>10?day(t.slice(0,10)):TM[+t.slice(5,7)-1]+' '+t.slice(2,4),Math.max(24,lx),H-foot/2);x.textAlign='left'}
const clip=(y,h,fn)=>{x.save();x.beginPath();x.rect(0,y,pw,h);x.clip();fn();x.restore()};
const L=(a,y,k,gap)=>{x.strokeStyle=k;x.lineWidth=1.6;x.beginPath();let on=0;for(let i=b;i<e;i++){if(a[i]==null){if(gap)on=0;continue}on++?x.lineTo(X(i),y(a[i])):x.moveTo(X(i),y(a[i]))}x.stroke();x.lineWidth=1};
const HL=(p,k,t,dash=[6,4])=>{if(!(p>mn&&p<mx))return;x.strokeStyle=k;x.setLineDash(dash);x.beginPath();x.moveTo(0,Y(p));x.lineTo(pw,Y(p));x.stroke();x.setLineDash([]);if(t){x.fillStyle=k;x.textAlign='right';x.fillText(t,pw-6,Y(p)-9);x.textAlign='left'}};
clip(0,ph,()=>{
if(has('zone'))[[s.demand,'95,214,139','โซนแรงซื้อ'],[s.supply,'255,122,112','โซนแรงขาย']].forEach(([a,k,n])=>{if(a&&a[1]>mn&&a[0]<mx){const t=Y(a[1]),h=Math.max(3,Y(a[0])-t);x.fillStyle=`rgba(${k},.16)`;x.fillRect(0,t,pw,h);x.fillStyle=`rgba(${k},.8)`;x.fillRect(0,t,pw,1);x.fillRect(0,t+h,pw,1);x.fillStyle=`rgb(${k})`;x.fillText(n+' '+z(a),6,k[0]=='9'?t+h+9:t-8)}});
if(CH.plan){const p=plan();if(p.e>p.s&&p.s>0){x.fillStyle='rgba(255,122,112,.10)';x.fillRect(pw*.6,Y(p.e),pw*.4,Y(p.s)-Y(p.e));if(p.t>p.e){x.fillStyle='rgba(95,214,139,.10)';x.fillRect(pw*.6,Y(p.t),pw*.4,Y(p.e)-Y(p.t))}}}
if(has('vol')){let V=1;for(let i=b;i<e;i++)V=Math.max(V,F.v[i]);for(let i=b;i<e;i++){const h=F.v[i]/V*(ph*.17);x.fillStyle=F.c[i]>=F.o[i]?'rgba(95,214,139,.35)':'rgba(255,122,112,.35)';x.fillRect(X(i)-bw*.4,ph-h,Math.max(1,bw*.8),h)}}
for(let i=b;i<e;i++){const u=F.c[i]>=F.o[i],t=Y(Math.max(F.c[i],F.o[i])),h=Math.max(1,Y(Math.min(F.c[i],F.o[i]))-t),w=Math.max(1,Math.min(26,bw*.72));x.fillStyle=u?'#5fd68b':'#ff7a70';x.fillRect(X(i)-(bw>4?.75:.5),Y(F.h[i]),bw>4?1.5:1,Math.max(1,Y(F.l[i])-Y(F.h[i])));x.fillRect(X(i)-w/2,t,w,h)}
ds.filter(d=>DEF[d.k].over).forEach(d=>val(F,d).forEach((a,j)=>L(a,Y,DEF[d.k].cs?DEF[d.k].cs[j]:d.c,DEF[d.k].gap)));
// เส้นที่วาดเอง
const ix=t=>{let l=0,r=F.t.length;while(l<r){const c=l+r>>1;F.t[c]<t?l=c+1:r=c}return Math.min(l,F.t.length-1)},fr=(CH.pt&&CH.hover?[{k:CH.tool,a:CH.pt,b:{t:F.t[Math.max(0,Math.min(e-1,b+Math.floor(CH.hover.x/bw)))],p:IV(CH.hover.y)}}]:[]);
[...(lines[s.sym]||[]),...fr].forEach(o=>{if(o.k=='h'){HL(o.a.p,'#ffc94d',f(o.a.p),[]);return}const x1=X(ix(o.a.t)),x2=X(ix(o.b.t)),y1=Y(o.a.p),y2=Y(o.b.p);
if(o.k=='t'){x.strokeStyle='#ffc94d';x.lineWidth=2;x.beginPath();x.moveTo(x1,y1);const ex=x2>x1?pw:x2;x.lineTo(ex,x2==x1?y2:y1+(y2-y1)/(x2-x1)*(ex-x1));x.stroke();x.lineWidth=1}
if(o.k=='f'){[0,.236,.382,.5,.618,.786,1].forEach(r=>{const p=o.b.p+(o.a.p-o.b.p)*r;if(p>mn&&p<mx){x.fillStyle=r==.5||r==.618||r==.382?'#ffc94d':'#a9a3cc';x.fillRect(Math.min(x1,x2),Y(p),pw,1);x.fillText(f(r*100,1)+'%  '+f(p),Math.max(4,Math.min(x1,x2)+4),Y(p)-8)}})}});
if(s.turn&&has('zone')){HL(s.turn.peak,'#4fd0c0','ยอดเดิม '+f(s.turn.peak),[1,4]);HL(s.turn.low,'#4fd0c0','จุดต่ำเดิม '+f(s.turn.low),[1,4])}
if(has('ew')&&s.ew){const w=s.ew[frame=='D'?'D':'W'];if(w){const pt=w.pts.map(q=>[X(ix(q[0])),Y(q[1]),q[2]]),k=w.dir=='up'?'#8be0a4':'#ff9f8f';x.strokeStyle=k;x.lineWidth=2;x.beginPath();pt.forEach((q,i)=>i?x.lineTo(q[0],q[1]):x.moveTo(q[0],q[1]));x.stroke();x.lineWidth=1;x.textAlign='center';pt.forEach((q,i)=>{const o=pt[i?i-1:1],hi=q[1]<o[1],y=q[1]+(hi?-14:14);x.fillStyle='#14131f';x.beginPath();x.arc(q[0],y,9,0,7);x.fill();x.strokeStyle=k;x.stroke();x.fillStyle=k;x.fillText(q[2],q[0],y+.5)});x.textAlign='left'}}
alerts.filter(a=>a.sym==s.sym&&!a.hit).forEach(a=>HL(a.p,'#ff9f45','เตือน '+f(a.p),[2,4]));
if(CH.plan){const p=plan();HL(p.e,'#f4efdc','เข้า '+f(p.e));HL(p.s,'#ff7a70','ตัดขาดทุน '+f(p.s));HL(p.t,'#5fd68b','เป้า '+f(p.t))}});
const tag=(y,t,bg,fg)=>{x.fillStyle=bg;x.fillRect(pw,y-10,ax,20);x.fillStyle=fg;x.fillText(t,pw+6,y)};
const lp=F.c.at(-1);if(lp<mx&&lp>mn){x.setLineDash([4,4]);x.strokeStyle='#ffc94d';x.beginPath();x.moveTo(0,Y(lp));x.lineTo(pw,Y(lp));x.stroke();x.setLineDash([]);tag(Y(lp),f(lp),'#ffc94d','#1b1a2e')}
const hv=CH.hover,hi=hv&&hv.x<pw?Math.max(b,Math.min(e-1,b+Math.floor(hv.x/bw))):null,at=hi??e-1;
sub.forEach((d,j)=>{const y0=ph+j*sh,Q=DEF[d.k],v=val(F,d),cs=Q.cs||[d.c];x.fillStyle='#4a4778';x.fillRect(0,y0,W,1);let lo=1/0,hh=-1/0;if(Q.r)[lo,hh]=Q.r;else{v.forEach(a=>{for(let i=b;i<e;i++)if(a[i]!=null){lo=Math.min(lo,a[i]);hh=Math.max(hh,a[i])}});if(Q.hist){hh=Math.max(1e-6,Math.abs(lo),Math.abs(hh));lo=-hh}}
if(hh==lo){hh+=1;lo-=1}const y=n=>y0+20+(hh-n)/(hh-lo)*(sh-27);
if(hh>lo&&isFinite(lo)){(Q.g||[]).forEach(n=>{if(n>=lo&&n<=hh){x.fillStyle='#4a4778';x.fillRect(0,y(n),pw,1);x.fillStyle='#b3aed0';x.fillText(n,pw+6,y(n))}});
if(Q.hist){x.fillStyle='#4a4778';x.fillRect(0,y(0),pw,1);for(let i=b;i<e;i++)if(v[1][i]!=null){const g=v[0][i]-v[1][i];x.fillStyle=g>=0?'rgba(95,214,139,.55)':'rgba(255,122,112,.55)';x.fillRect(X(i)-bw*.35,Math.min(y(0),y(g)),Math.max(1,bw*.7),Math.max(1,Math.abs(y(g)-y(0))))}}
v.forEach((a,i)=>L(a,y,cs[i]))}
let tx=6;x.fillStyle='#f4efdc';const nm=Q.n+(d.p?' '+d.p:'');x.fillText(nm,tx,y0+11);tx+=x.measureText(nm).width+10;v.forEach((a,i)=>{const t=a[at]==null?'–':Q.big?big(a[at]):f(a[at],Q.dg||2);x.fillStyle=cs[i];x.fillText(t,tx,y0+11);tx+=x.measureText(t).width+10})});
if(hi!=null){x.strokeStyle='#d8d4ea';x.setLineDash([3,3]);x.beginPath();x.moveTo(X(hi),0);x.lineTo(X(hi),H-foot);if(hv.y<ph){x.moveTo(0,hv.y);x.lineTo(pw,hv.y)}x.stroke();x.setLineDash([]);if(hv.y<ph)tag(hv.y,f(IV(hv.y)),'#f4efdc','#1b1a2e');const t=day(F.t[hi],1),w=x.measureText(t).width+12,l=Math.max(0,Math.min(pw-w,X(hi)-w/2));x.fillStyle='#f4efdc';x.fillRect(l,H-foot,w,foot);x.fillStyle='#1b1a2e';x.fillText(t,l+6,H-foot/2)}
CH.geo={b,e,bw,ph,pw,IV,F};const pc=at?F.c[at-1]:F.o[at],ch=(F.c[at]/pc-1)*100;
$('ro').innerHTML=`<b>${day(F.t[at],1)}</b> <span>เปิด <b>${f(F.o[at])}</b></span> <span>สูง <b>${f(F.h[at])}</b></span> <span>ต่ำ <b>${f(F.l[at])}</b></span> <span>ปิด <b>${f(F.c[at])}</b></span> <span class="${ch>0?'up':ch<0?'down':''}">${ch>0?'+':''}${f(ch)}%</span> <span>วอลุ่ม <b>${big(F.v[at])}</b></span>`+ds.filter(d=>DEF[d.k].over).map(d=>` <span style="color:${d.k=='st'?'#b3aed0':d.c}">${DEF[d.k].n}${d.p?' '+d.p:''} ${val(F,d).filter(a=>a[at]!=null).map(a=>f(a[at])).join(' / ')||'–'}</span>`).join('')}
// ---- แถบอินดิเคเตอร์: เพิ่ม ลบ ปรับจำนวนแท่ง
function chips(){ST.set('ind',CH.ind);$('ic').innerHTML=CH.ind.map((d,i)=>`<span class="chip" ${okF(d)?'':'data-off="1" title="ใช้กับกรอบเวลานี้ไม่ได้"'}><i style="background:${DEF[d.k].cs?DEF[d.k].cs[0]:DEF[d.k].mark?'#8a87a8':d.c}"></i>${DEF[d.k].n}${d.p?`<input type="number" min="2" max="400" value="${d.p}" data-i="${i}" aria-label="จำนวนแท่งของ ${DEF[d.k].n}">`:''}<button data-x="${i}" aria-label="ลบ ${DEF[d.k].n}">×</button></span>`).join('')}
$('ia').innerHTML='<option value="">+ เพิ่มอินดิเคเตอร์</option>'+[['บนกราฟราคา',d=>d.over||d.mark],['ช่องด้านล่าง',d=>!d.over&&!d.mark]].map(([n,t])=>`<optgroup label="${n}">${Object.entries(DEF).filter(([,d])=>t(d)).map(([k,d])=>`<option value="${k}">${d.n}${d.intra?' (15 นาที / 1 ชม.)':''}</option>`).join('')}</optgroup>`).join('');
$('ia').onchange=e=>{const k=e.target.value;e.target.value='';if(!k)return;if(!DEF[k].p&&CH.ind.some(d=>d.k==k))return;CH.ind.push({k,p:DEF[k].p,c:COL.find(c=>!CH.ind.some(d=>d.c==c))||COL[CH.ind.length%8]});chips();draw()};
$('ic').onclick=e=>{const i=e.target.dataset.x;if(i!=null){CH.ind.splice(+i,1);chips();draw()}};
$('ic').onchange=e=>{const i=e.target.dataset.i;if(i!=null){CH.ind[i].p=Math.max(2,Math.min(400,Math.round(+e.target.value)||DEF[CH.ind[i].k].p));chips();draw()}};
$('ir').onclick=()=>{CH.ind=STD();chips();draw()};
// ---- ซูม เลื่อน วาดเส้น
function zoom(k,at=1){const F=CH.data[CH.key];if(!F)return;const o=CH.n,N=F.c.length;CH.n=Math.max(15,Math.min(N,o*k));CH.end+=(o-CH.n)*(1-at);draw()}
const PT=new Map();let pin=0,moved=0;const pos=e=>{const r=cv.getBoundingClientRect();return{x:e.clientX-r.left,y:e.clientY-r.top}};
const HINT={h:'คลิกที่ระดับราคาที่ต้องการ',t:'คลิกจุดเริ่ม แล้วคลิกจุดที่สอง',f:'คลิกจุดเริ่มของรอบ แล้วคลิกจุดจบ',a:'คลิกที่ราคาที่อยากให้เตือน'};
function tool(k){CH.tool=CH.tool==k?null:k;CH.pt=null;[...$('tools').querySelectorAll('[data-d]')].forEach(b=>b.setAttribute('aria-pressed',b.dataset.d==CH.tool));$('hint').textContent=HINT[CH.tool]||'หมุนล้อเมาส์เพื่อซูม ลากเพื่อดูย้อนหลัง ชี้ที่แท่งเพื่อดูราคา';draw()}
function put(p){const g=CH.geo;if(!g||p.y>g.ph||p.x>g.pw)return;const i=Math.max(0,Math.min(g.e-1,g.b+Math.floor(p.x/g.bw))),v=+g.IV(p.y).toFixed(3),a={t:g.F.t[i],p:v};if(CH.tool=='a'){addAlert(v);tool(null);return}
if(CH.tool!='h'&&!CH.pt){CH.pt=a;draw();return}(lines[sel]=lines[sel]||[]).push(CH.tool=='h'?{k:'h',a}:{k:CH.tool,a:CH.pt,b:a});ST.set('lines',lines);tool(null)}
cv.addEventListener('wheel',e=>{e.preventDefault();const p=pos(e),w=cv.clientWidth-66;if(Math.abs(e.deltaX)>Math.abs(e.deltaY)){CH.end-=e.deltaX/(w/CH.n);draw()}else zoom(e.deltaY>0?1.15:1/1.15,Math.max(0,Math.min(1,p.x/w)))},{passive:false});
cv.onpointerdown=e=>{cv.setPointerCapture(e.pointerId);PT.set(e.pointerId,pos(e));pin=0;moved=0;CH.hover=pos(e);draw()};
cv.onpointermove=e=>{const p=pos(e),o=PT.get(e.pointerId),w=cv.clientWidth-66;if(o){moved+=Math.abs(p.x-o.x)+Math.abs(p.y-o.y);if(PT.size==1&&!CH.tool)CH.end+=(p.x-o.x)/(w/CH.n);PT.set(e.pointerId,p)}if(PT.size==2){const [a,b]=[...PT.values()],d=Math.abs(a.x-b.x)+20;if(pin)zoom(pin/d,(a.x+b.x)/2/w);pin=d}CH.hover=p;draw()};
cv.onpointerup=e=>{PT.delete(e.pointerId);pin=0;if(CH.tool&&moved<8)put(pos(e))};cv.onpointercancel=e=>{PT.delete(e.pointerId);pin=0};cv.onpointerleave=e=>{if(e.pointerType=='mouse'){CH.hover=null;draw()}};
cv.onkeydown=e=>{const k={ArrowLeft:()=>{CH.end+=5;draw()},ArrowRight:()=>{CH.end-=5;draw()},'+':()=>zoom(.8),'=':()=>zoom(.8),'-':()=>zoom(1.25)}[e.key];if(k){e.preventDefault();k()}};
$('tools').onclick=e=>{const b=e.target.closest('button');if(!b)return;const a=b.dataset;if(a.z)zoom(+a.z);if(a.d)tool(a.d);
if(a.t){CH[a.t]=CH[a.t]?0:1;ST.set('log',CH.log);b.setAttribute('aria-pressed',!!CH[a.t]);draw()}
if(a.u&&lines[sel]){if(a.u=='1')lines[sel].pop();else lines[sel]=[];ST.set('lines',lines);draw()}
if(a.r){const F=CH.data[CH.key];if(!F)return;const T=new Date(F.t.at(-1));T.setMonth(T.getMonth()-a.r);const i=+a.r?F.t.findIndex(t=>new Date(t)>=T):0;CH.n=F.t.length-Math.max(0,i);CH.end=0;draw()}
if(a.full){const on=$('det').classList.toggle('full');b.textContent=on?'ย่อกลับ':'เต็มจอ';document.body.style.overflow=on?'hidden':'';draw()}};
addEventListener('keydown',e=>{if(e.key=='Escape'){if(CH.tool)tool(CH.tool);else if($('det').classList.contains('full'))$('fullb').click()}});
document.querySelector('[data-t=log]').setAttribute('aria-pressed',!!CH.log);chips();
// ---- เตือนราคา
function addAlert(p){const s=D.stocks.find(x=>x.sym==sel);if(!s||!(p>0))return;alerts.push({id:Date.now(),sym:sel,p:+p.toFixed(2),up:p>=s.price});ST.set('alerts',alerts);showAlerts();draw();try{if(self.Notification&&Notification.permission=='default')Notification.requestPermission().catch(()=>{})}catch(e){}}
function showAlerts(){$('al').innerHTML=alerts.map(a=>`<span class="chip" ${a.hit?'data-hit="1"':''}>${E(a.sym)} ${a.up?'ขึ้นถึง':'ลงถึง'} ${f(a.p)}${a.hit?' ถึงแล้ว '+E(a.hit):''}<button data-x="${a.id}" aria-label="ลบการเตือน">×</button></span>`).join('')||'<small>ยังไม่มี กดปุ่มเตือนเหนือกราฟ แล้วคลิกราคาที่ต้องการ</small>'}
$('al').onclick=e=>{const i=e.target.dataset.x;if(i){alerts=alerts.filter(a=>a.id!=i);ST.set('alerts',alerts);showAlerts();draw()}};
function checkAlerts(){let n=0;alerts.forEach(a=>{const s=D.stocks.find(x=>x.sym==a.sym);if(s&&!a.hit&&(a.up?s.price>=a.p:s.price<=a.p)){a.hit=new Date().toLocaleTimeString('th-TH',{hour:'2-digit',minute:'2-digit'});n++;try{if(self.Notification&&Notification.permission=='granted')new Notification(`${a.sym} ถึง ${f(a.p)}`,{body:`ราคาล่าสุด ${f(s.price)} (ช้าราว 15 นาที)`})}catch(e){}}});if(n)ST.set('alerts',alerts);showAlerts()}
// ---- ภาพรวมตลาด
function market(){const S=D.stocks,n=S.length;if(!n){$('mk').hidden=true;return}$('mk').hidden=false;const X=D.index,pct=k=>Math.round(S.filter(s=>s[k]).length/n*100),a50=pct('a50'),a200=pct('a200'),cn=fn=>S.filter(fn).length;
const c=X.c,m=k=>c.length>=k?c.slice(-k).reduce((a,b)=>a+b,0)/k:null,l=c.at(-1),g=(l/c.at(-2)-1)*100,o5=m(50)!=null&&l>m(50),o2=m(200)!=null&&l>m(200),st=o5&&o2&&a50>=50?['เอื้อต่อการซื้อ','up','ดัชนีอยู่เหนือค่าเฉลี่ย 50 และ 200 วัน และหุ้นส่วนใหญ่ขึ้นตาม']:!o5&&!o2&&a50<50?['ควรตั้งรับ','down','ดัชนีอยู่ใต้ค่าเฉลี่ย 50 และ 200 วัน และหุ้นส่วนใหญ่อ่อนตัว']:['เลือกเป็นรายตัว','side','สัญญาณยังขัดกัน บางตัวแข็งแรง บางตัวอ่อน'];
const cat={};S.forEach(s=>s.cats.forEach(k=>(cat[k]=cat[k]||[]).push(s.r1)));const R=Object.entries(cat).map(([k,a])=>[k,a.reduce((x,y)=>x+y,0)/a.length,a.length]).sort((a,b)=>b[1]-a[1]),M=Math.max(1,...R.map(r=>Math.abs(r[1])));
$('mm').innerHTML=`<div><span>${E(X.name)}</span><b>${f(l)} <em class="${g>0?'up':g<0?'down':''}">${g>0?'+':''}${f(g)}%</em></b></div><div><span>สภาพตลาด</span><b class="${st[1]}">${st[0]}</b><small>${st[2]}</small></div><div><span>เหนือเส้น 50 วัน</span><b>${a50}%</b><div class="mt"><i style="width:${a50}%"></i></div></div><div><span>เหนือเส้น 200 วัน</span><b>${a200}%</b><div class="mt"><i style="width:${a200}%"></i></div></div><div><span>วันนี้ ขึ้น / ลง</span><b><em class="up">${cn(s=>s.chg>0)}</em> / <em class="down">${cn(s=>s.chg<0)}</em></b></div><div><span>จุดสูงสุด / ต่ำสุด 52 สัปดาห์</span><b><em class="up">${cn(s=>s.nh)}</em> / <em class="down">${cn(s=>s.nl)}</em></b></div>`;
$('sec').innerHTML=R.map(([k,v,n])=>`<button data-c="${E(k)}"><span>${E(k)} (${n})</span><span class="sb"><i style="${v>=0?'left:50%':'right:50%'};width:${Math.abs(v)/M*50}%;background:${v>=0?'var(--up)':'var(--dn)'}"></i></span><b class="${v>0?'up':'down'}">${v>0?'+':''}${f(v,1)}%</b></button>`).join('')}
$('sec').onclick=e=>{const b=e.target.closest('button');if(b){$('fc').value=b.dataset.c;list();$('ttl').scrollIntoView()}};
// ---- แผนเทรดและสมุดเทรด
function calc(){const P=+$('cp').value,r=+$('cr').value,fee=(+$('cf').value||0)/100,{e,s,t}=plan();if(CH.plan)draw();if(!(e>s&&s>0)){$('co').textContent='จุดตัดขาดทุนต้องต่ำกว่าราคาเข้า';return null}
const los=e-s+fee*(e+s),q=Math.floor(Math.min(P*r/100/los,P/(e*(1+fee)))/100)*100,win=t-e-fee*(t+e),rr=win/los;
$('co').innerHTML=(q?`<b>ซื้อได้ไม่เกิน ${f(q,0)} หุ้น</b> ใช้เงิน ${f(q*e,0)} บาท (${f(q*e/P*100,0)}% ของพอร์ต)<br>ถ้าโดนตัด เสียราว ${f(q*los,0)} บาท ถ้าถึงเป้า ได้ราว ${f(q*win,0)} บาท`:'งบนี้ซื้อไม่ถึง 100 หุ้นตามความเสี่ยงที่ตั้ง')+`<br>กำไรต่อความเสี่ยง <b class="${rr>=2?'up':rr>=1?'':'down'}">${f(rr,1)} เท่า</b>${rr<1.95?' (ต่ำกว่า 2 เท่า)':''}`;return{q,los}}
function setPlan(s){$('ce').value=s.price;$('cs').value=s.stop;const k=(+$('cf').value||0)/100,l=s.price-s.stop+k*(s.price+s.stop);$('ct').value=(Math.ceil((2*l+s.price*(1+k))/(1-k)*100)/100).toFixed(2)}
['cp','cr','cs','ce','ct','cf'].forEach(i=>$(i).oninput=calc);
$('cb').onclick=()=>{const c=calc(),p=plan();if(!c||!c.q)return;trades.unshift({id:Date.now(),d:new Date().toLocaleDateString('th-TH',{day:'numeric',month:'short',year:'2-digit'}),sym:sel,e:p.e,s:p.s,t:p.t,q:c.q,fee:+$('cf').value||0,why:$('cw').value.trim(),x:null});$('cw').value='';ST.set('trades',trades);journal();$('jr').scrollIntoView({block:'nearest'})};
const tR=(t,x)=>{const k=t.fee/100;return (x-t.e-k*(x+t.e))/(t.e-t.s+k*(t.e+t.s))};
function journal(){const C=trades.filter(t=>t.x!=null).map(t=>tR(t,t.x)),w=C.filter(r=>r>0),l=C.filter(r=>r<=0),av=a=>a.length?a.reduce((x,y)=>x+y,0)/a.length:null,op=trades.filter(t=>t.x==null),risk=op.reduce((a,t)=>a+t.q*Math.max(0,t.e-t.s),0),P=+$('cp').value||1,sg=(v,n=2)=>v==null?'–':(v>0?'+':'')+f(v,n);
$('js').innerHTML=[['ปิดแล้ว',C.length+' ไม้'],['ชนะ',C.length?f(w.length/C.length*100,0)+'%':'–'],['ไม้ชนะเฉลี่ย',sg(av(w))+(w.length?'R':'')],['ไม้แพ้เฉลี่ย',sg(av(l))+(l.length?'R':'')],['ผลเฉลี่ยต่อไม้',sg(av(C))+(C.length?'R':'')],['เสี่ยงรวมตอนนี้',`${f(risk,0)} บาท (${f(risk/P*100,1)}%)`]].map(a=>`<div><span>${a[0]}</span><b>${a[1]}</b></div>`).join('');
$('jb').innerHTML=trades.map(t=>{const s=D.stocks.find(x=>x.sym==t.sym),x=t.x??(s&&s.price),r=x==null?null:tR(t,x);return `<tr><td>${E(t.d)}</td><td><b>${E(t.sym)}</b></td><td class="n">${f(t.e)}</td><td class="n">${f(t.s)}</td><td class="n">${f(t.t)}</td><td class="n">${f(t.q,0)}</td><td class="n">${t.x==null?`<input type="number" step="0.01" value="${x??''}" data-p="${t.id}" aria-label="ราคาขาย ${E(t.sym)}">`:f(t.x)}</td><td class="n ${r>0?'up':r<0?'down':''}">${sg(r)}R</td><td class="w">${E(t.why)}</td><td>${t.x==null?`<button data-c="${t.id}">ปิดไม้</button> `:''}<button data-x="${t.id}">ลบ</button></td></tr>`}).join('')||'<tr><td colspan="10">ยังไม่มีรายการ วางแผนในหน้าหุ้น แล้วกดบันทึกลงสมุดเทรด</td></tr>'}
$('jb').onclick=e=>{const a=e.target.dataset;if(a.c){const t=trades.find(t=>t.id==a.c),v=+$('jb').querySelector(`[data-p="${a.c}"]`).value;if(!(v>0))return;t.x=v}else if(a.x)trades=trades.filter(t=>t.id!=a.x);else return;ST.set('trades',trades);journal()};
$('jc').onclick=async()=>{const q=v=>'"'+String(v??'').replace(/"/g,'""').replace(/^([=+@])/,"'$1")+'"',c=[['วันที่','หุ้น','เข้า','ตัดขาดทุน','เป้า','จำนวน','ขาย','R','เหตุผล'],...trades.map(t=>[t.d,t.sym,t.e,t.s,t.t,t.q,t.x,t.x==null?'':tR(t,t.x).toFixed(2),t.why])].map(r=>r.map(q).join(',')).join('\n');try{await navigator.clipboard.writeText(c);$('jc').textContent='คัดลอกแล้ว'}catch(e){$('jc').textContent='คัดลอกไม่ได้'}setTimeout(()=>$('jc').textContent='คัดลอกเป็น CSV',1800)};
$('sb').onclick=()=>{star=star.includes(sel)?star.filter(x=>x!=sel):[...star,sel];ST.set('star',star);list();starB()};
const starB=()=>{$('sb').textContent=star.includes(sel)?'★ ติดตามอยู่':'☆ ติดตาม';$('sb').setAttribute('aria-pressed',star.includes(sel))};
$('ad').onsubmit=async e=>{e.preventDefault();const s=$('as').value.trim().toUpperCase();if(!s)return;$('am').textContent='กำลังเพิ่ม '+s;try{const j=await(await fetch('/api/add',{method:'POST',headers:{'X-Room':'1'},body:s})).json();if(j.error){$('am').textContent=j.error;return}$('am').textContent='เพิ่ม '+s+' แล้ว';$('as').value='';got(await(await fetch('/api/data')).json());go(s)}catch(x){$('am').textContent='เพิ่มไม่สำเร็จ'}};
addEventListener('resize',()=>sel&&draw());
// ---- pixel room ----
const R=$('room'),g0=R.getContext('2d'),still=matchMedia('(prefers-reduced-motion:reduce)').matches;let g=g0,talk=5,talkT=0,tk=0;
const RW=480,RH=336,K='#2b2a45',HUB=298;
// home = ที่นั่ง, ay = ทางเดินหน้าโต๊ะ, desk = มุมซ้ายบนของโต๊ะ
const P=[[78,114,124],[158,114,124],[78,188,199],[158,188,199],[238,114,124],[404,300,316],[84,300,316],[238,188,199]].map((p,i)=>({hx:p[0],hy:p[1],ay:p[2],x:p[0],y:p[1],path:[],dir:'u',rest:120+i*70,i}));
const B=(x,y,w,h,c)=>{g.fillStyle=c;g.fillRect(Math.round(x),Math.round(y),w,h)};
const O=(x,y,w,h,c,hi,lo)=>{B(x,y,w,h,K);B(x+1,y+1,w-2,h-2,c);if(hi)B(x+1,y+1,w-2,1,hi);if(lo)B(x+1,y+h-3,w-2,2,lo)};
const hair=['#6b4226','#33284d','#d9572f','#d8d5e6','#263250','#4a3226','#9a3450','#e7b84a'],hairH=['#8d5c38','#4c3d70','#f27d4b','#f3f1fa','#3b4c74','#6b4b38','#c04e6c','#f7d780'],skin=['#f4c9a2','#d99e73','#f4c9a2','#ecba94','#c98a60','#f4c9a2','#e3ab82','#d99e73'];
function man(p,t){const i=p.i,c=A[i].c,h=hair[i],hh=hairH[i],s=skin[i],mv=p.path.length&&!p.wait,sit=!p.path.length,f=mv?(t>>3)%4:0,bob=mv?f%2:(t+i*13>>5)%2,x=Math.round(p.x)-8,y=Math.round(p.y)-27+(sit?4:0)+bob,d=sit?'u':p.dir;
if(!sit){B(x+2,p.y-1,12,3,'rgba(30,25,60,.22)');const a=mv?[0,2,0,-2][f]:0;B(x+4,y+20,4,6-bob-Math.max(0,a),K);B(x+8,y+20,4,6-bob-Math.max(0,-a),K);B(x+5,y+20,2,4-bob-Math.max(0,a),'#4b5480');B(x+9,y+20,2,4-bob-Math.max(0,-a),'#4b5480')}
// ตัว
B(x+3,y+12,10,9,K);B(x+4,y+13,8,7,c);B(x+4,y+18,8,2,'rgba(30,25,60,.2)');
const sw=mv?[0,1,0,-1][f]:sit&&(t+i*7>>3)%2?1:0;
if(d=='l'||d=='r'){B(x+6,y+13+sw,4,6,K);B(x+7,y+13+sw,2,4,c);B(x+7,y+17+sw,2,2,s)}else{const up=sit?-1:0;B(x+1,y+13+sw+up,3,6,K);B(x+12,y+13-sw+up,3,6,K);B(x+2,y+13+sw+up,1,4,c);B(x+13,y+13-sw+up,1,4,c);B(x+2,y+(sit?12:17)+sw,1,2,s);B(x+13,y+(sit?12:17)-sw,1,2,s)}
if(d=='d'){B(x+7,y+13,2,3,'#fbf6e8');if(i==5)B(x+7,y+14,2,5,'#c23b3b')}
// หัว
B(x+2,y+1,12,12,K);B(x+3,y,10,1,K);B(x+1,y+3,14,8,K);B(x+2,y+2,12,10,h);B(x+3,y+1,10,1,h);B(x+4,y+2,6,2,hh);
const long=i==3||i==4||i==6;
if(d=='d'){B(x+3,y+6,10,6,s);B(x+3,y+5,3,2,h);B(x+10,y+5,3,2,h);if((t+i*37)%150>5){B(x+5,y+8,1,2,K);B(x+10,y+8,1,2,K)}B(x+4,y+10,1,1,'#e98f7c');B(x+11,y+10,1,1,'#e98f7c');if(i==3){B(x+4,y+7,3,1,K);B(x+9,y+7,3,1,K);B(x+7,y+8,2,1,K)}}
if(d=='l'||d=='r'){const r=d=='r',X=(o,w)=>r?x+o:x+16-o-w;B(X(8,6),y+6,6,6,s);B(X(8,3),y+5,3,3,h);if((t+i*37)%150>5)B(X(11,1),y+8,1,2,K);B(X(12,1),y+10,1,1,'#e98f7c')}
if(d=='u'){B(x+3,y+9,10,3,h);B(x+5,y+5,1,5,hh)}
if(long){if(d=='u'){B(x+2,y+12,12,4,K);B(x+3,y+12,10,3,h)}else{B(x+1,y+10,2,5,h);B(x+13,y+10,2,5,h)}}
if(i==0){B(x+1,y+6,2,4,'#fbf6e8');B(x+13,y+6,2,4,'#fbf6e8');B(x+3,y-1,10,1,'#fbf6e8')}
if(i==3){B(x+5,y-3,6,4,K);B(x+6,y-2,4,3,h)}
if(i==6){B(x+0,y+3,16,2,K);B(x+1,y+3,14,1,'#b58a52');B(x+3,y-2,10,5,K);B(x+4,y-1,8,3,'#c99c60');B(x+4,y+1,8,1,'#6b4226')}
if(sit){O(x+1,y+17,14,9,'#5a6394','#7d87bd','#464d78');B(x+7,y+26,2,3,K);B(x+3,y+28,10,2,K)}}
const chair=p=>{const x=p.hx-7,y=p.hy-6;O(x,y-2,14,9,'#5a6394','#7d87bd','#464d78');B(x+6,y+7,2,3,K);B(x+2,y+9,10,2,K)};
function plant(x,y,s){B(x-1,y+9,12,2,'rgba(30,25,60,.18)');O(x,y,10,10,'#c8694a','#e58c66','#a3503a');const G=['#2f7d5b','#48a874','#7bcf8d'];(s?[[-3,-7,5,7,0],[8,-6,5,6,0],[1,-12,4,12,1],[5,-10,4,10,1],[3,-14,3,8,2],[-1,-5,3,4,2],[9,-4,2,3,2]]:[[0,-6,4,6,0],[6,-7,4,7,0],[3,-10,4,10,1],[4,-9,1,6,2]]).forEach(q=>{B(x+q[0]-1,y+q[1]-1,q[2]+2,q[3]+1,K)});(s?[[-3,-7,5,7,0],[8,-6,5,6,0],[1,-12,4,12,1],[5,-10,4,10,1],[3,-14,3,8,2],[-1,-5,3,4,2],[9,-4,2,3,2]]:[[0,-6,4,6,0],[6,-7,4,7,0],[3,-10,4,10,1],[4,-9,1,6,2]]).forEach(q=>B(x+q[0],y+q[1],q[2],q[3],G[q[4]]))}
const book=(x,y,n,k)=>{for(let i=0;i<n;i++)B(x+i*3,y+(i*k%3),2,8-(i*k%3),['#e0605a','#f2b84b','#58a6d6','#6cc08b','#b48ae0'][(i*k+n)%5])};
function wallFace(x,y,w,h,c,c2){B(x,y,w,h,c);B(x,y+h-5,w,5,c2);B(x,y+h-1,w,1,K)}
function win(x,y){const H=new Date().getHours(),n=H<6||H>=18,sk=n?['#26315e','#3f4a86']:['#8fd0f0','#c8ecf8'];O(x,y,40,24,sk[0]);B(x+1,y+13,38,10,sk[1]);[[2,9],[8,13],[14,7],[22,11],[28,15],[34,8]].forEach(([o,h])=>{B(x+o,y+23-h,5,h,n?'#1b2148':'#7fa3c4');if(n)B(x+o+1,y+25-h,1,1,'#ffd76b'),B(x+o+3,y+28-h,1,1,'#ffd76b')});B(x+19,y+1,2,22,'#fbf6e8');B(x-1,y+24,42,2,K);B(x,y+24,40,1,'#fbf6e8')}
function board(x,y,w,k){O(x,y,w,24,'#fdfcf7');B(x+1,y+22,w-2,1,'#c9c6dc');if(k){[8,5,11,14,10,16].forEach((h,i)=>B(x+4+i*5,y+20-h,3,h,['#6cc08b','#e0605a'][i==1||i==4?1:0]))}else{B(x+4,y+5,14,1,'#58a6d6');B(x+4,y+9,20,1,'#8a87a8');B(x+4,y+13,17,1,'#8a87a8');B(x+w-12,y+5,7,7,'#f2b84b');B(x+w-11,y+14,7,5,'#e98fb4')}}
function cubicle(p,wood){const x=p.hx-34,y=p.hy-54,c=A[p.i].c;
if(!wood){B(x+2,y+48,64,4,'rgba(30,25,60,.10)');O(x-2,y-2,72,16,'#eceaf5','#fff');B(x,y+3,68,9,'#c5cbe3');B(x,y+3,68,1,'#aab2d2');B(x+3,y+5,14,5,c);B(x+3,y+5,14,1,'rgba(255,255,255,.5)');B(x+52,y+4,5,6,'#fff6c9');B(x+59,y+5,5,5,'#f7c3d6');O(x-2,y-2,4,42,'#eceaf5');O(x+66,y-2,4,42,'#eceaf5')}
O(x+2,y+12,64,28,wood?'#a86a44':'#dcb98a',wood?'#c98a5e':'#f0d5aa',wood?'#824d31':'#b98f62');B(x+3,y+32,62,1,wood?'#824d31':'#b98f62');
O(x+5,y+20,9,11,'#fdfcf7');B(x+7,y+23,5,1,'#8a87a8');B(x+7,y+25,4,1,'#8a87a8');B(x+7,y+27,5,1,'#8a87a8');
O(x+25,y+26,18,5,'#e6e4f0');for(let i=0;i<7;i++)B(x+27+i*2,y+28,1,1,'#8a87a8');O(x+45,y+26,4,5,'#e6e4f0');
[()=>{O(x+55,y+22,7,7,'#fff');B(x+57,y+24,3,3,'#7a4a2c')},()=>{book(x+53,y+15,4,2);B(x+53,y+24,11,1,K)},()=>{O(x+54,y+22,9,4,'#e0605a');B(x+56,y+20,5,2,K)},()=>{plant(x+54,y+24,0)},()=>{O(x+53,y+21,10,9,'#58a6d6');B(x+55,y+23,6,1,'#fff');B(x+55,y+26,4,1,'#fff')},()=>{O(x+53,y+18,2,12,K);O(x+49,y+15,12,5,'#f2b84b');B(x+50,y+29,9,2,K)},()=>{for(let k=0;k<4;k++)O(x+53,y+28-k*3,11,4,'#fdfcf7')},()=>{O(x+53,y+20,11,11,'#4fd0c0');B(x+56,y+22,5,5,'#ff9f45');B(x+57,y+20,2,3,'#ffd76b')}][p.i]()}
function screens(p,t){const x=p.hx-34,y=p.hy-54;[[17,18],[36,18]].forEach(([o,w],k)=>{B(x+o+7,y+22,4,3,K);O(x+o,y+9,w,14,'#1d3f66');for(let i=0;i<7;i++){const q=(still?0:t>>4)+i*1.7+p.i*2+k*3;if(p.i==6)B(x+o+3,y+11+(i%5)*2,4+Math.floor((Math.sin(q)+1)*4),1,i%3?'#9fd4f2':'#ffd76b');else{const h=2+Math.floor((Math.sin(q)+1)*3.5);B(x+o+2+i*2,y+21-h,1,h,k?'#8be0a4':i%3==1?'#ff9c90':'#8fd3f7')}}B(x+o+1,y+10,w-2,1,'rgba(255,255,255,.25)')})}
const BG=document.createElement('canvas');BG.width=RW;BG.height=RH;
function paint(){g=BG.getContext('2d');B(0,0,RW,RH,'#1b1a2e');
// พื้น
B(4,4,472,328,'#f6f4fb');B(10,46,460,160,'#cfd3e2');for(let y=46;y<206;y+=16)for(let x=10;x<470;x+=16){B(x,y,16,1,'#c1c6d8');B(x,y,1,16,'#c1c6d8');if((x*7+y*3)%5==0)B(x+1,y+1,15,15,'#d6dae7')}
const planks=(x0,x1,a,b)=>{for(let y=238;y<326;y+=8){B(x0,y,x1-x0,8,a);B(x0,y+7,x1-x0,1,b);for(let x=x0+((y/8)%2?20:4);x<x1;x+=36)B(x,y,1,7,b)}};planks(10,276,'#d9b48c','#c49a70');planks(322,470,'#b98363','#a06c4e');
B(282,206,34,120,'#cfd3e2');for(let y=206;y<326;y+=16)B(282,y,34,1,'#c1c6d8');
// ผนัง
wallFace(10,10,460,36,'#dfe3f3','#b4bbd8');wallFace(10,210,266,30,'#8fc0b8','#5f948d');wallFace(322,210,148,30,'#8d7fb3','#65588c');
const W=(x,y,w,h)=>{B(x,y,w,h,K);B(x+1,y+1,w-2,h-2,'#f6f4fb')};W(4,4,472,7);W(4,4,7,328);W(469,4,7,328);W(4,325,472,7);W(4,205,279,6);W(315,205,161,6);W(276,205,7,88);W(315,205,7,88);
// ของติดผนังห้องใหญ่
win(18,15);win(66,15);win(388,15);board(118,15,42,1);board(324,15,42,0);
O(440,14,20,20,'#fdfcf7');B(449,18,2,7,K);B(449,24,6,2,K);
O(300,16,14,18,'#f2b84b');B(303,20,8,8,'#e0605a');
[...P.slice(0,5),P[7]].forEach(p=>cubicle(p));
// มุมประชุมและแพนทรี
B(356,156,84,34,'rgba(30,25,60,.12)');[[368,142],[396,142],[424,142]].forEach(q=>O(q[0]-7,q[1],14,10,'#e58c66','#f7b08d','#c06a48'));O(352,150,88,32,'#eadfca','#fffaf0','#c4b394');B(356,162,16,8,'#fff');B(358,164,9,1,'#8a87a8');B(358,167,11,1,'#8a87a8');O(388,158,16,11,'#5a6394');B(390,160,12,7,'#8fd3f7');O(416,160,6,6,'#fff');B(418,162,2,2,'#7a4a2c');[[368,184],[396,184],[424,184]].forEach(q=>O(q[0]-7,q[1],14,9,'#e58c66','#f7b08d','#c06a48'));
O(330,54,72,24,'#eceaf5','#fff','#b4bbd8');B(354,56,1,21,'#b4bbd8');B(378,56,1,21,'#b4bbd8');O(334,44,18,17,'#4a4f78');B(337,48,12,5,'#e0605a');B(340,55,5,4,'#fff');O(358,50,10,9,'#e0605a');O(384,51,6,7,'#fff');O(391,51,6,7,'#f2b84b');
O(410,46,18,32,'#eceaf5','#fff','#b4bbd8');O(412,38,14,14,'#8fd3f7');B(414,40,3,9,'#dff4ff');B(414,58,3,3,'#e0605a');B(420,58,3,3,'#58a6d6');
O(438,58,26,20,'#8a90b5','#aeb4d6','#6b7199');O(441,48,20,13,'#eceaf5');B(444,45,14,5,'#fff');B(456,55,2,2,'#6cc08b');
plant(456,190,1);plant(16,192,1);plant(286,52,0);
// ห้องข่าว
O(14,232,34,44,'#a86a44','#c98a5e','#824d31');[236,250,264].forEach((y,i)=>{B(16,y-1,30,11,'#5f3a26');book(18,y+1,8,i+1)});
P[6]&&cubicle(P[6]);O(130,214,34,18,'#c98a5e');[[134,217,'#fff6c9'],[143,218,'#f7c3d6'],[152,217,'#bfe3f5'],[139,224,'#fff'],[149,225,'#fff6c9']].forEach(q=>B(q[0],q[1],7,5,q[2]));O(174,213,40,20,'#4c7fb0');[[178,217,10,6],[190,216,9,9],[202,218,8,6],[182,225,5,4]].forEach(q=>B(q[0],q[1],q[2],q[3],'#8fd0a0'));
B(150,282,92,28,'#c9566b');B(152,284,88,24,'#dd7485');B(156,288,80,16,'#e88f9c');O(156,246,78,26,'#3f8f92','#62b7b5','#2d6c70');O(152,252,9,24,'#3f8f92','#62b7b5');O(229,252,9,24,'#3f8f92','#62b7b5');B(195,256,1,14,'#2d6c70');O(166,254,12,10,'#f2b84b');O(176,288,42,14,'#dcb98a','#f0d5aa','#b98f62');B(182,291,9,6,'#fff');B(200,290,5,5,'#e0605a');plant(258,246,1);plant(16,308,1);
// ห้องหัวหน้า
B(352,290,104,30,'#4f8f86');B(354,292,100,26,'#65a89d');win(332,212);O(384,214,26,18,'#f2b84b');B(387,217,20,12,'#fdfcf7');B(391,221,12,1,'#8a87a8');B(393,224,8,1,'#8a87a8');O(424,213,38,20,'#a86a44');book(427,215,11,2);B(426,224,34,1,K);B(430,227,6,4,'#f2b84b');B(446,226,5,5,'#fff');P[5]&&cubicle(P[5],1);plant(328,248,1);plant(452,250,1);O(326,304,20,16,'#8a90b5','#aeb4d6','#6b7199');B(334,311,4,1,K);g=g0}
paint();
function room(t){g.drawImage(BG,0,0);
O(172,12,118,28,'#16283f');const l=D.stocks.slice().sort(by('total'))[0];if(l){const q=k=>l.mini.map(b=>b[k]),c=q(3),o=q(0),h=q(1),lo=q(2),M=Math.max(...h),m=Math.min(...lo),Y=p=>15+(M-p)/(M-m||1)*21;c.forEach((p,i)=>{const k=p>=o[i]?'#8be0a4':'#ff9c90',a=Y(Math.max(p,o[i])),b=Y(Math.min(p,o[i]));B(177+i*4,Y(h[i]),1,Math.max(1,Y(lo[i])-Y(h[i])),k);B(176+i*4,a,3,Math.max(1,b-a),k)})}
P.forEach(p=>screens(p,t))}
// จุดแวะ: [ทางเดินที่ใช้, จุดบนทางเดิน, จุดยืน, หันหน้า]
const SPOT=[[124,343,88,'u'],[124,419,88,'u'],[124,451,88,'u'],[124,139,62,'u',298],[316,195,282,'u'],[199,340,170,'r'],[124,230,58,'u',298]];
function trip(p){let q;if(Math.random()<.6){const s=SPOT[Math.floor(Math.random()*7)];q=s[4]?[124,HUB,60,'u',s[1]+10]:s}else{const o=P[Math.floor(Math.random()*P.length)];if(o==p)return;q=[o.ay,o.hx+20,o.ay,'l']}
const end=q[4]?[q[4],q[2]]:[q[1],q[2]];if(P.some(o=>o!=p&&(Math.hypot(o.x-end[0],o.y-end[1])<18||o.dest&&Math.hypot(o.dest[0]-end[0],o.dest[1]-end[1])<18)))return;
const go=[[p.hx,p.ay]];if(q[0]!=p.ay)go.push([HUB,p.ay],[HUB,q[0]]);go.push([q[1],q[0]],[q[1],q[2]]);if(q[4])go.push(end);p.dest=end;p.face=q[3];p.path=[...go,0,...go.slice(0,-1).reverse(),[p.hx,p.hy]]}
function step(){P.forEach(p=>{if(!p.path.length){p.dir='u';if(--p.rest<0&&P.filter(q=>q.path.length).length<4){trip(p);p.rest=250+Math.random()*600}return}
if(p.wait){if(--p.wait<=0){p.wait=0;p.dest=null}return}if(!p.path[0]){p.path.shift();p.dir=p.face;p.wait=110+Math.random()*140|0;return}
const [x,y]=p.path[0],dx=x-p.x,dy=y-p.y,d=Math.hypot(dx,dy);if(d<1){p.x=x;p.y=y;p.path.shift()}else{p.dir=Math.abs(dx)>Math.abs(dy)?dx>0?'r':'l':dy>0?'d':'u';p.x+=dx/d*.85;p.y+=dy/d*.85}})}
function loop(){tk++;if(!still)step();room(tk);const it=[];P.forEach(p=>{it.push([p.y,()=>man(p,still?20:tk)]);if(p.path.length)it.push([p.hy-9,()=>chair(p)])});it.sort((a,b)=>a[0]-b[0]).forEach(k=>k[1]());
if(D.stocks.length){if(++talkT>260){talkT=0;talk=(talk+1)%A.length}const p=P[talk],b=$('bub');if(talkT<2||b.hidden){b.hidden=false;b.textContent=A[talk].n+': '+A[talk].say(D.stocks.slice().sort(A[talk].sort))}b.style.left=Math.min(82,Math.max(18,p.x/4.8))+'%';b.style.top=Math.max(20,(p.y-30)/3.36)+'%'}
if(!still)requestAnimationFrame(loop);else setTimeout(loop,1000)}
R.onclick=e=>{const r=R.getBoundingClientRect(),x=(e.clientX-r.left)/r.width*480,y=(e.clientY-r.top)/r.height*336;const b=P.map(p=>[Math.min(Math.hypot(p.x-x,p.y-12-y),Math.hypot(p.hx-x,p.hy-32-y)),p.i]).sort((a,b)=>a[0]-b[0])[0];if(b[0]<32)screen(b[1])};
function got(d){D=d;$('stat').textContent=d.updated?`โหลดล่าสุด ${d.updated} · ${d.stocks.length} ตัว${d.demo?'':' · ราคาช้าราว 15 นาที'}`:d.message;
$('warn').textContent=d.demo?'ตัวอย่าง: ชื่อหุ้นและราคาทั้งหมดเป็นข้อมูลสมมติ':[d.message&&d.updated?d.message:'',d.status=='error'?'ยังโหลดข้อมูลไม่ได้ จะลองใหม่ทุก 1 นาที: '+d.message:'',d.missing&&d.missing.length?'ข้อมูลไม่ครบ ไม่นำมาคิด: '+d.missing.join(', '):'',d.newsErr||'',!d.demo&&d.stocks.length?(d.fund.done<d.fund.all||!d.fund.all?`กำลังโหลดงบการเงิน ${d.fund.done}/${d.fund.all||'…'} คะแนนเติบโตจะทยอยขึ้น`:d.fund.ok<d.fund.all?`ไม่ได้งบการเงินของ ${d.fund.all-d.fund.ok} ตัว ตัวที่ขาดใช้ราคาเทียบ SET แทน และมีป้าย (จากราคา)`:''):''].filter(Boolean).join(' · ');
$('ad').hidden=!!d.demo||CLOUD;market();checkAlerts();journal();opts($('fc'),'ทุกหมวดธุรกิจ','cats');opts($('ft'),'ทุกประเภท','types');list();if(!sel&&d.stocks.length){sel=d.stocks.slice().sort(by('total'))[0].sym;list();detail(true)}else if(sel)detail();const q=D.stocks.find(x=>x.sym==sel);if(q)stockNews(q)}
async function poll(){try{const d=await(await fetch(CLOUD?'data.json?'+Date.now():'/api/data')).json();if(d.rev!==D.rev||d.fund.done!==D.fund?.done||d.updated!==D.updated||!d.stocks.length||d.message!==D.message||d.newsAt!==D.newsAt||d.newsErr!==D.newsErr)got(d)}catch(e){$('warn').textContent=CLOUD?'โหลดข้อมูลไม่ได้ ตรวจอินเทอร์เน็ตแล้วเปิดใหม่':'ติดต่อโปรแกรมไม่ได้ ตรวจว่าหน้าต่าง trading_room.py ยังเปิดอยู่'}setTimeout(poll,CLOUD?180000:!D.stocks.length?3000:D.fund&&D.fund.done<D.fund.all?8000:60000)}
const PRE=/*DATA*/null;PRE?got(PRE):(list(),poll());loop();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            body, kind = HTML.encode(), "text/html; charset=utf-8"
        elif self.path == "/api/data":
            body, kind = json.dumps(STATE, ensure_ascii=False).encode(), "application/json; charset=utf-8"
        elif self.path.startswith("/api/chart?"):
            body = json.dumps(chart_data(self.path.split("?", 1)[1]), ensure_ascii=False).encode()
            kind = "application/json; charset=utf-8"
        elif self.path.startswith("/api/news?s=") and urllib.parse.unquote(self.path[12:]) in STOCKS and not STATE["demo"]:
            try:
                out = {"items": stock_news(urllib.parse.unquote(self.path[12:]))}
            except Exception as e:
                out = {"items": [], "error": str(e)}
            body, kind = json.dumps(out, ensure_ascii=False).encode(), "application/json; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        # ต้องมี X-Room เพื่อไม่ให้เว็บอื่นสั่งโปรแกรมนี้ได้
        if self.path != "/api/add" or self.headers.get("X-Room") != "1":
            self.send_error(404)
            return
        n = min(int(self.headers.get("Content-Length") or 0), 50)
        body = json.dumps(add_stock(self.rfile.read(n).decode("utf-8", "ignore").strip().upper()), ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    if "--demo" in sys.argv:
        demo_data()
    else:
        ensure_yfinance()
        threading.Thread(target=worker, daemon=True).start()
        threading.Thread(target=news_worker, daemon=True).start()
        threading.Thread(target=fund_worker, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}"
    print("เปิดห้องเทรดที่", url, "(กด Ctrl+C เพื่อหยุด)")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("ปิดห้องเทรดแล้ว")


if __name__ == "__main__":
    main()
