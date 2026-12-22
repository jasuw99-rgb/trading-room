"""รันบน GitHub Actions: โหลดราคา คิดคะแนน สร้างหน้าเว็บ แล้วแจ้งเตือนทาง Telegram และอีเมล

รหัสทั้งหมดอ่านจาก GitHub Secrets เท่านั้น ห้ามเขียนรหัสลงในไฟล์ไหนของที่นี่ เพราะทุกคนเปิดอ่านได้
"""
import datetime as dt
import hashlib
import html
import json
import math
import os
import re
import smtplib
import sys
import time
import urllib.error
import urllib.request
from email.message import EmailMessage

os.environ["TZ"] = "Asia/Bangkok"
if hasattr(time, "tzset"):
    time.tzset()

import trading_room as t

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR, SITE = os.path.join(HERE, "state"), os.path.join(HERE, "site")
MEMO = os.path.join(STATE_DIR, "memo.json")
env = lambda k: os.environ.get(k, "").strip()
TOKEN, CHAT, GMAIL, GPASS, URL = (env(k) for k in ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID", "GMAIL_USER", "GMAIL_APP_PASSWORD", "SITE_URL"))
if not URL and "/" in env("GITHUB_REPOSITORY"):
    owner, repo = env("GITHUB_REPOSITORY").lower().split("/", 1)
    URL = f"https://{owner}.github.io/" + ("" if repo == owner + ".github.io" else repo + "/")


# ---------- ส่งข้อความ ----------
def telegram(method, **data):
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", json.dumps(data).encode(),
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return json.load(res)
    except urllib.error.HTTPError as e:
        print("Telegram ตอบว่า", e.code, "(401 = token ผิด, 400 = chat id ผิด, 403 = ยังไม่ได้ทักบอท)")
    except Exception as e:
        print("ส่ง Telegram ไม่ได้:", type(e).__name__)   # ไม่พิมพ์รายละเอียด เพราะอาจมี token ปนมา


def tell_chat_id():
    """ยังไม่ได้ใส่ chat id: ตอบกลับทุกคนที่ทักบอทไว้ด้วยเลขของเขาเอง"""
    res = telegram("getUpdates") or {}
    ids = {u["message"]["chat"]["id"] for u in res.get("result", []) if "message" in u}
    for i in ids:
        telegram("sendMessage", chat_id=i, text=f"เลข chat id ของคุณคือ\n{i}\n\nเอาไปใส่ใน GitHub Secrets ชื่อ TELEGRAM_CHAT_ID")
    print("ตอบ chat id กลับไปแล้ว" if ids else "ยังไม่มีใครทักบอท ทักบอทใน Telegram ก่อน แล้วรันใหม่")


def push(lines):
    if not (TOKEN and CHAT):
        return False
    text, ok = "", True
    for ln in lines + [None]:
        if ln is None or len(text) + len(ln) > 3800:
            ok = bool(telegram("sendMessage", chat_id=CHAT, text=text, parse_mode="HTML",
                               link_preview_options={"is_disabled": True})) and ok
            text = ""
        if ln is not None:
            text += ln + "\n"
    return ok


def mail(subject, lines):
    if not (GMAIL and GPASS):
        return False
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = subject, GMAIL, GMAIL
    m.set_content(html.unescape(re.sub(r"<[^>]+>", "", "\n".join(lines))))
    m.add_alternative('<div style="font:16px/1.6 sans-serif">' + "<br>".join(lines) + "</div>", subtype="html")
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
            s.login(GMAIL, GPASS.replace(" ", ""))
            s.send_message(m)
        return True
    except Exception as e:
        print("ส่งอีเมลไม่ได้:", type(e).__name__)
        return False


# ---------- รายการของผู้ใช้ ----------
def my_list():
    """อ่านจากช่องลับ MY_LIST คั่นด้วยบรรทัดใหม่หรือจุลภาค เช่น PTT, KBANK > 200"""
    watch, alerts = [], []
    for ln in re.split(r"[\n,;]", env("MY_LIST")):
        m = re.fullmatch(r"([A-Z0-9&-]{1,12})(?:\s*(>=?|<=?)\s*(\d+(?:\.\d+)?))?", ln.strip().upper())
        if not m:
            continue
        if m[1] not in watch:
            watch.append(m[1])
        if m[2]:
            alerts.append((m[1], m[2][0], float(m[3])))
    return watch, alerts


def key(s, op, p):
    """จำว่าเตือนข้อไหนไปแล้วโดยไม่เก็บชื่อหุ้นหรือราคาตรงๆ"""
    return hashlib.sha256(f"{TOKEN}{s}{op}{p}".encode()).hexdigest()[:16]


# ---------- หน้าเว็บ ----------
def intraday_all(syms):
    """กราฟ 15 นาทีและ 1 ชั่วโมง โหลดรวดเดียว ถ้าไม่ได้ก็ข้าม"""
    import yfinance as yf
    out = {}
    for fr, period in (("15", "60d"), ("60", "6mo")):
        try:
            df = yf.download([s + ".BK" for s in syms], period=period, interval=fr + "m", group_by="ticker",
                             auto_adjust=False, progress=False, threads=True)
            if df.index.tz is not None:
                df = df.tz_convert("Asia/Bangkok")
            have = set(df.columns.get_level_values(0))
            for s in syms:
                if s + ".BK" not in have:
                    continue
                x = df[s + ".BK"].dropna(subset=["Open", "High", "Low", "Close"])
                if s in t.RELISTED:
                    x = x[[i.date() >= t.RELISTED[s] for i in x.index]]
                if len(x):
                    out.setdefault(s, {})[fr] = t.frame_out(
                        [[i, float(o), float(h), float(l), float(c), 0.0 if math.isnan(v) else float(v)]
                         for i, o, h, l, c, v in zip(x.index, x["Open"], x["High"], x["Low"], x["Close"], x["Volume"])])
        except Exception as e:
            print("ไม่ได้กราฟ", fr, "นาที:", e)
    return out


def build_site():
    os.makedirs(os.path.join(SITE, "chart"), exist_ok=True)
    dump = lambda name, x: open(os.path.join(SITE, name), "w", encoding="utf-8").write(json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    t.STATE["rev"] = int(time.time())
    dump("data.json", t.STATE)
    small = intraday_all([x["sym"] for x in t.STATE["stocks"]])
    for x in t.STATE["stocks"]:
        dump(f"chart/{x['sym']}.json", {**t.CHARTS[x["sym"]], **small.get(x["sym"], {})})
    page = t.HTML.replace("/*CLOUD*/false", "true").replace("<title>", '<meta name="robots" content="noindex"><title>', 1)
    with open(os.path.join(SITE, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(page)


# ---------- ข้อความ ----------
b = lambda x: f"<b>{html.escape(str(x))}</b>"
n = lambda x, d=2: "–" if x is None else f"{x:,.{d}f}"
sg = lambda x, d=2: "–" if x is None else f"{x:+,.{d}f}%"


def summary(memo, watch):
    S = {x["sym"]: x for x in t.STATE["stocks"]}
    ix, L = t.STATE["index"], list(S.values())
    c = ix["c"]
    a50 = round(sum(x["a50"] for x in L) / len(L) * 100)
    out = [b(f"สรุปห้องเทรดของจักรกฤษณ์ {t.STATE['updated']}"), "",
           f"{html.escape(ix['name'])} {n(c[-1])} ({sg((c[-1] / c[-2] - 1) * 100)})",
           f"ขึ้น {sum(x['chg'] > 0 for x in L)} ลง {sum(x['chg'] < 0 for x in L)} เหนือเส้น 50 วัน {a50}%"]
    if watch:
        out += ["", b("ที่ติดตาม")] + [f"{b(s)} {n(S[s]['price'])} ({sg(S[s]['chg'])}) เกรด {S[s]['grade']}" +
                                       (f" · {html.escape(', '.join(S[s]['signals'][:2]))}" if S[s]["signals"] else "") for s in watch if s in S]
    top = sorted((x for x in L if x["grade"] == "A"), key=lambda x: -x["total"])
    out += ["", b(f"เกรด A ({len(top)} ตัว)")] + [f"{b(x['sym'])} {n(x['price'])} · {html.escape(x['style'])} · {x['total']} คะแนน · RS {x['rs']}" for x in top[:8]]
    old = memo.get("dayGrade", {})
    up = [s for s in S if s in old and S[s]["grade"] < old[s]]
    dn = [s for s in S if s in old and S[s]["grade"] > old[s]]
    if up: out.append("เกรดดีขึ้น: " + ", ".join(f"{html.escape(s)} {old[s]}→{S[s]['grade']}" for s in up[:12]))
    if dn: out.append("เกรดลดลง: " + ", ".join(f"{html.escape(s)} {old[s]}→{S[s]['grade']}" for s in dn[:12]))
    ph = sorted((x for x in L if x["turn"] and x["turn"]["stage"] == "เริ่มกลับตัว"), key=lambda x: -x["turn"]["score"])
    if ph:
        out += ["", b("ฟีนิกซ์: เริ่มกลับตัว")] + [f"{b(x['sym'])} {n(x['price'])} · ต่ำกว่ายอด {n(x['turn']['now'], 0)}% · {x['turn']['score']}/100 · {x['turn']['verdict']}" for x in ph[:5]]
    nw = [x for x in t.STATE["news"] if x["syms"]][:4] or t.STATE["news"][:3]
    if nw:
        out += ["", b("ข่าว")] + [f'<a href="{html.escape(x["url"], quote=True)}">{html.escape(x["title"])}</a>' + (f" ({html.escape(', '.join(x['syms']))})" if x["syms"] else "") for x in nw]
    return out + foot()


WORLD = [("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq"), ("^N225", "Nikkei"), ("^HSI", "Hang Seng"), ("BZ=F", "น้ำมันเบรนท์"), ("GC=F", "ทองคำ"), ("THB=X", "บาทต่อดอลลาร์")]


def world():
    try:
        got = t.download([k for k, _ in WORLD], "1mo")
    except Exception as e:
        print("ไม่ได้ตลาดโลก:", e)
        return []
    out = []
    for k, name in WORLD:
        if k in got and len(got[k][0]) > 1:
            x = got[k][0]
            out.append(f"{html.escape(name)} {n(x[-1][4])} ({sg((x[-1][4] / x[-2][4] - 1) * 100)})")
    return out


def news_lines(k):
    L = [x for x in t.STATE["news"] if x["syms"]] + [x for x in t.STATE["news"] if not x["syms"]]
    return [f'<a href="{html.escape(x["url"], quote=True)}">{html.escape(x["title"])}</a>' + (f" ({html.escape(', '.join(x['syms']))})" if x["syms"] else "") for x in L[:k]]


def market_state():
    L, c = t.STATE["stocks"], t.STATE["index"]["c"]
    a50 = sum(x["a50"] for x in L) / len(L) * 100
    over = [len(c) >= k and c[-1] > sum(c[-k:]) / k for k in (50, 200)]
    word = "เอื้อต่อการซื้อ" if all(over) and a50 >= 50 else "ควรตั้งรับ" if not any(over) and a50 < 50 else "เลือกเป็นรายตัว"
    return word, a50


def plan_line(x):
    """จุดเข้า จุดตัด เป้า ตามสูตรเดียวกับหน้าแผนเทรด"""
    p, stop = x["price"], x["stop"]
    if not (stop and 0 < stop < p):
        return []
    fee = .0017
    risk = p - stop + fee * (p + stop)
    target = (2 * risk + p * (1 + fee)) / (1 - fee)
    qty = int(min(1000 / risk, 100000 / (p * (1 + fee))) // 100 * 100)
    z = x["demand"]
    ew = x["ew"]["W"]
    return [f"{b(x['sym'])} {n(p)} · เกรด {x['grade']} · {html.escape(x['style'])} · RS {x['rs']}",
            f"  ตัดขาดทุน {n(stop)} ({sg((stop / p - 1) * 100, 1)}) · เป้า {n(target)} ({sg((target / p - 1) * 100, 1)})",
            f"  โซนแรงซื้อ {n(z[0])}–{n(z[1])}" if z else "  ไม่มีโซนแรงซื้อใกล้ราคา",
            f"  พอร์ต 1 แสน เสี่ยง 1% ซื้อได้ {qty:,} หุ้น" if qty else "  พอร์ต 1 แสน เสี่ยง 1% ซื้อไม่ถึง 100 หุ้น"] + \
           ([f"  Elliott สัปดาห์: {'ขาขึ้น' if ew['dir'] == 'up' else 'ขาลง'} คลื่น {ew['wave']}{'' if ew['sure'] else ' (รอยืนยัน)'}"] if ew else [])


def morning(memo, watch, alerts):
    S = {x["sym"]: x for x in t.STATE["stocks"]}
    word, a50 = market_state()
    last = max(x["date"] for x in S.values())
    out = [b("ห้องเทรดของจักรกฤษณ์: ก่อนตลาดเปิด"), f"ราคาหุ้นไทยล่าสุดวันที่ {last}", "", f"สภาพตลาด: {b(word)} · เหนือเส้น 50 วัน {a50:.0f}%"]
    w = world()
    if w:
        out += ["", b("ตลาดโลกล่าสุด")] + w
    if watch:
        out += ["", b("ที่ติดตาม วันนี้ดูระดับไหน")]
        for s in watch:
            if s in S:
                x = S[s]
                out.append(f"{b(s)} {n(x['price'])} · รับ {n(x['demand'][1]) if x['demand'] else '–'} · ต้าน {n(x['supply'][0]) if x['supply'] else '–'} · หลุด {n(x['stop'])} ผิดแผน")
    near = [f"{b(s)} อีก {abs(p / S[s]['price'] - 1) * 100:.1f}% ถึง {n(p)}" for s, op, p in alerts if s in S and abs(p / S[s]["price"] - 1) < .03]
    if near:
        out += ["", b("ใกล้ราคาที่ตั้งเตือน")] + near
    hot = sorted((x for x in S.values() if x["signals"] and x["grade"] in "AB"), key=lambda x: (-len(x["signals"]), -x["total"]))[:6]
    if hot:
        out += ["", b("น่าดูวันนี้")] + [f"{b(x['sym'])} {n(x['price'])} · เกรด {x['grade']} · {html.escape(', '.join(x['signals'][:2]))}" for x in hot]
    nw = news_lines(6)
    return out + (["", b("ข่าว")] + nw if nw else []) + foot()


def weekly(memo, watch):
    L = t.STATE["stocks"]
    word, a50 = market_state()
    c = t.STATE["index"]["c"]
    out = [b("แผนเทรดสัปดาห์หน้า"), "", f"{html.escape(t.STATE['index']['name'])} {n(c[-1])} · 5 วันทำการ {sg((c[-1] / c[-6] - 1) * 100)}",
           f"สภาพตลาด: {b(word)} · เหนือเส้น 50 วัน {a50:.0f}%",
           {"เอื้อต่อการซื้อ": "เปิดไม้ใหม่ได้ตามแผน", "ควรตั้งรับ": "ลดจำนวนไม้ เน้นรักษาเงินต้น", "เลือกเป็นรายตัว": "เลือกเฉพาะตัวที่แรงกว่าตลาด อย่ารีบเต็มพอร์ต"}[word]]
    cat = {}
    for x in L:
        for k in x["cats"]:
            cat.setdefault(k, []).append(x["r1"])
    rank = sorted(((sum(v) / len(v), k) for k, v in cat.items()), reverse=True)
    out += ["", b("กลุ่ม 1 เดือน"), "แรง: " + ", ".join(f"{html.escape(k)} {sg(v, 1)}" for v, k in rank[:3]), "อ่อน: " + ", ".join(f"{html.escape(k)} {sg(v, 1)}" for v, k in rank[-3:])]
    # เลือกตัวแรง ไม่ร้อนเกิน และไม่กระจุกกลุ่มเดียว
    pick, used = [], {}
    for x in sorted((x for x in L if x["grade"] == "A" and (x["rs"] or 0) >= 60 and (x["rsi"] or 0) < 75), key=lambda x: (-x["total"], -x["rs"])):
        if used.get(x["cats"][0], 0) < 2 and len(pick) < 5:
            pick.append(x)
            used[x["cats"][0]] = used.get(x["cats"][0], 0) + 1
    out += ["", b("ตัวเด่นตามสูตร")]
    for x in pick:
        out += plan_line(x) + [""]
    if not pick:
        out += ["สัปดาห์นี้ไม่มีตัวที่ผ่านเงื่อนไข ไม่จำเป็นต้องเข้า", ""]
    ph = sorted((x for x in L if x["turn"] and x["turn"]["verdict"] == "น่าศึกษาต่อ"), key=lambda x: -x["turn"]["score"])[:3]
    if ph:
        out += [b("หุ้นพลิกฟื้นที่ควรอ่านงบต่อ")]
        for x in ph:
            out += [f"{b(x['sym'])} {n(x['price'])} · ต่ำกว่ายอด {n(x['turn']['now'], 0)}% · {x['turn']['score']}/100 · หลุด {n(x['turn']['low'])} ถือว่ายังไม่ฟื้น"]
        out.append("")
    S = {x["sym"]: x for x in L}
    if watch:
        out.append(b("ที่ติดตาม"))
        for s in watch:
            if s in S:
                out += plan_line(S[s])
        out.append("")
    nw = news_lines(4)
    out += ([b("ข่าว")] + nw + [""] if nw else []) + ["แผนนี้มาจากสูตร ยังไม่ผ่านการทดสอบย้อนหลัง ราคาเข้าคิดจากราคาปิดล่าสุด ถ้าวันจันทร์เปิดห่างไปมากให้คิดใหม่"]
    return out + foot()


def foot():
    return ["", "ราคาช้าราว 15 นาที ใช้คัดกรอง ไม่ใช่คำแนะนำซื้อขาย"] + ([f'<a href="{html.escape(URL, quote=True)}">เปิดห้องเทรด</a>'] if URL else [])


def changes(memo, alerts, today):
    """เตือนเฉพาะเรื่องใหม่ เรื่องละครั้งต่อวัน"""
    S, out = {x["sym"]: x for x in t.STATE["stocks"]}, []
    said = memo["said"] if memo.get("saidDay") == today else []
    fired = set(memo.get("fired", []))
    for s, op, p in alerts:
        k = key(s, op, p)
        hit = s in S and (S[s]["price"] >= p if op == ">" else S[s]["price"] <= p)
        if hit and k not in fired:
            out.append(f"🔔 {b(s)} {'ขึ้นถึง' if op == '>' else 'ลงถึง'} {n(p)} (ตอนนี้ {n(S[s]['price'])})")
        (fired.add if hit else fired.discard)(k)
    for s, x in S.items():
        was = memo.get("last", {}).get(s)
        now = [x["grade"], x["turn"]["verdict"] if x["turn"] else ""]
        if was and now[0] == "A" != was[0] and s + "A" not in said:
            said.append(s + "A")
            out.append(f"⬆️ {b(s)} ขึ้นเป็นเกรด A จาก {was[0]} ราคา {n(x['price'])} สาย{html.escape(x['style'])}")
        if was and now[1] == "น่าศึกษาต่อ" != was[1] and s + "P" not in said:
            said.append(s + "P")
            out.append(f"🔥 {b(s)} ฟีนิกซ์ให้ “น่าศึกษาต่อ” {x['turn']['score']}/100 ราคา {n(x['price'])} ต่ำกว่ายอด {n(x['turn']['now'], 0)}%")
    known = {key(*a) for a in alerts}
    memo.update(said=said, saidDay=today, fired=sorted(fired & known), last={s: [x["grade"], x["turn"]["verdict"] if x["turn"] else ""] for s, x in S.items()})
    return out


def main():
    os.makedirs(STATE_DIR, exist_ok=True)
    if TOKEN and not CHAT:
        tell_chat_id()
    try:
        with open(MEMO, encoding="utf-8") as fh:
            memo = json.load(fh)
    except (OSError, ValueError):
        memo = {}
    watch, alerts = my_list()
    for s in watch:
        t.STOCKS.setdefault(s, ["เพิ่มเอง"])
    t.FUND_CACHE = os.path.join(STATE_DIR, "fund.json")
    for i in range(3):
        try:
            t.refresh()
            break
        except Exception as e:
            print("โหลดราคาไม่สำเร็จ รอบที่", i + 1, e)
            time.sleep(20 * (i + 1))
    if len(t.STATE["stocks"]) < len(t.STOCKS) / 2:
        sys.exit("ได้ราคาไม่ถึงครึ่ง หยุดไว้ก่อน หน้าเว็บเดิมยังอยู่")
    t.load_fundamentals()
    t.refresh_news()
    build_site()

    now = dt.datetime.now()
    today = now.date().isoformat()
    traded = max(x["date"] for x in t.STATE["stocks"]) == today
    first = not memo.get("last")
    kind = {"morning": "เช้า", "evening": "เย็น", "weekly": "แผนสัปดาห์"}.get(env("KIND"), "") if env("EVENT") == "workflow_dispatch" else ""
    news = changes(memo, alerts, today)
    if news and not first:
        push([b("ห้องเทรดของจักรกฤษณ์ แจ้งเตือน"), ""] + news + foot())

    def send(name, subject, lines):
        ok = [push(lines), mail(subject, lines)]
        print(name, "| Telegram:", "ส่งแล้ว" if ok[0] else "ไม่ได้ส่ง", "| อีเมล:", "ส่งแล้ว" if ok[1] else "ไม่ได้ส่ง")

    day = f"{now.day}/{now.month}"
    wd = now.weekday()
    # แต่ละแบบส่งวันละครั้ง ถ้ารอบแรกมาช้า รอบถัดไปจะส่งแทน
    if kind == "เช้า" or (not kind and wd < 5 and 7 <= now.hour < 12 and memo.get("morningDay") != today):
        send("เช้า", f"ห้องเทรดของจักรกฤษณ์ ก่อนตลาดเปิด {day}", morning(memo, watch, alerts))
        if not kind:
            memo["morningDay"] = today
    evening = traded and now.hour >= 17 and memo.get("summaryDay") != today
    if kind == "เย็น" or (not kind and evening):
        send("เย็น", f"สรุปห้องเทรดของจักรกฤษณ์ {day}", summary(memo, watch))
        if evening:
            memo["summaryDay"] = today
            memo["dayGrade"] = {x["sym"]: x["grade"] for x in t.STATE["stocks"]}
    if kind == "แผนสัปดาห์" or (not kind and wd == 6 and now.hour >= 17 and memo.get("weekDay") != today):
        send("แผนสัปดาห์", f"แผนเทรดสัปดาห์หน้า {day}", weekly(memo, watch))
        if not kind:
            memo["weekDay"] = today
    memo.setdefault("dayGrade", {x["sym"]: x["grade"] for x in t.STATE["stocks"]})
    with open(MEMO, "w", encoding="utf-8") as fh:
        json.dump(memo, fh, ensure_ascii=False)
    print("เสร็จ", len(t.STATE["stocks"]), "ตัว ขาด", len(t.STATE.get("missing", [])), "ตัว ข่าว", len(t.STATE["news"]))


if __name__ == "__main__":
    main()
