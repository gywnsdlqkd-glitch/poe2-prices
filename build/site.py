"""웹 시세판의 화면을 만든다: out/data/prices.json (값) + texts.json (글의 틀) + uses.txt (쓰임 한 줄) + emotions.json (액체 감정 조합) + templates/ + static/ -> out/ 의 쪽들.

실행: python site.py [--out 폴더] [--base 뿌리 주소] [--icons] [--now 시각]
- 표준 라이브러리만 쓴다. 쪽마다 값 · 그래프(SVG) · 표가 이미 들어 있고, static/app.js 는 찾기 · 거르개 · 줄 세우기 · 그래프 바꾸기만 거든다.
- 쪽 안의 링크는 상대 경로다. 뿌리 주소(BASE_URL)는 검색 사이트가 읽는 곳(canonical · hreflang · og · sitemap)과 404 쪽에만 든다.
- 품목 그림(--icons)은 기본이 꺼짐이다. 켜면 GGG 그림 서버의 주소를 그대로 걸고, 파일로 받아 두지 않는다. 주소는 prices.json 의 icon 이나
  이 폴더의 icons.json ({"divine-orb": "https://web.poecdn.com/…"}) 에서 읽는다. 주소를 모르는 품목은 이름만 보인다.
"""
import argparse, datetime, hashlib, html, json, math, os, pathlib, re, shutil, sys
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

HERE = pathlib.Path(__file__).resolve().parent
WEB = HERE.parent
BASE_URL = "https://gywnsdlqkd-glitch.github.io/poe2-prices/"
REPO = "https://github.com/gywnsdlqkd-glitch/poe2pricecheck-releases"
EXE = REPO + "/releases/latest/download/Poe2PriceCheck.exe"
INTRO = "https://gywnsdlqkd-glitch.github.io/poe2pricecheck-releases/"
ICON_HOST = "https://web.poecdn.com/"
NOTICE = "This product isn't affiliated with or endorsed by Grinding Gear Games in any way."       # GGG 개발자 문서가 정한 문장 그대로

LANGS = ("ko", "en")
CATS = ("currency", "rune", "omen", "essence", "soulcore", "gem", "fragment", "other")
DAYS, HOURS = 7, 24                 # w 는 8칸(7일 전 … 지금), d 는 25칸(24시간 전 … 지금)
LATE = 3                            # 자료가 이 시간보다 더 낡으면 그 사실을 적는다 (app.js 도 쪽에 적힌 이 값을 쓴다)
MOVERS, SIDE_MOVERS, ALIKE = 6, 5, 8
ENOUGH = 10                         # 품목이 이보다 적은 종류는 자기 쪽을 만들지 않는다 (첫 쪽의 표를 걸러 보이기만 한다)
KIND_MOVERS, BUSY = 5, 6            # 종류 쪽의 오른 것 · 내린 것과 거래가 많은 것의 줄 수
MIX = "emotion"                     # 액체 감정 조합 쪽의 자리
SOURCES = {"Path of Building 2": "https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2", "repoe-fork/poe2": "https://github.com/repoe-fork/poe2"}        # 조합 자료의 출처 (둘 다 MIT)
KST = datetime.timedelta(hours=9)
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()

UI = {
    "ko": {
        "locale": "ko_KR", "dir": "", "brand": "Poe2PriceCheck 시세표", "get": "프로그램 받기", "intro": "프로그램 소개", "other_name": "English",
        "up": "오늘 오른 것", "down": "오늘 내린 것", "all": "전체 시세", "none": "없음",
        "every": "전체", "find": "이름 · 초성 찾기", "no_match": "맞는 이름 없음", "more": "모두 보기",
        "col_name": "이름", "col_trend": "추이", "col_price": "시세", "day": "1일", "days": "{0}일",
        "range": "{0}일 최저~최고", "range_tip": "왼쪽 끝 최저 · 오른쪽 끝 최고 · 점 지금", "volume": "24시간 거래량", "thin": "거래 적음",
        "at": "{0} 기준", "late": "갱신 지연 · {0} 전 값", "n_hours": "{0}시간", "n_days": "{0}일",
        "chart": "가격 그래프", "h24": "24시간", "nums": "값 표", "no_chart": "그래프를 그릴 거래 기록 부족", "no_trade": "거래 없음",
        "when": "때", "low": "최저", "high": "최고", "now": "지금",
        "story": {"low": "최근 {span} 가운데 {low_at:이/가} {low:으로/로} 가장 낮고, {high_at:이/가} {high:으로/로} 가장 높았습니다.",
                  "high": "최근 {span} 가운데 {high_at:이/가} {high:으로/로} 가장 높고, {low_at:이/가} {low:으로/로} 가장 낮았습니다.",
                  "past": "최근 {span} 가운데 {low_at:이/가} {low:으로/로} 가장 낮고, {high_at:이/가} {high:으로/로} 가장 높았습니다.",
                  "same": "최근 {span} 동안 {low} 그대로입니다."},
        "as": "다른 화폐로 본 값", "alike": "비슷한 품목", "faq": "묻고 답하기",
        "rate": "환율", "rates": {"divine-orb": "디바인 오브(신성한 오브) 1개 = {0} 엑잘티드 오브", "chaos-orb": "카오스 오브 1개 = {0} 엑잘티드 오브"},
        "busy": "거래가 많은 것", "busy_sub": "24시간 거래액 비중", "search": "찾기",
        "mix": "감정 조합", "mix_all": "액체 감정 조합표", "own": "가진 감정", "find_mix": "패시브 · 효과 찾기", "no_mix": "맞는 조합 없음",
        "col_cost": "재료 값", "col_order": "넣는 차례", "col_passive": "패시브", "col_effect": "효과", "from": "조합 자료",
        "band": "게임에서는 아이템에 Ctrl+E", "band_sub": "장비 시세까지 바로",
        "source": "값은 게임 안 화폐 거래소의 거래 기록으로 낸 것입니다.",
        "fan": "팬이 만든 페이지 · " + NOTICE, "ask": "문의",
        "lost_title": "페이지 없음", "lost": "지금 거래되지 않는 품목이거나 바뀐 주소", "home": "시세표로",
        "unit": {"exalted": "엑잘", "divine": "신성", "chaos": "카오스"},
    },
    "en": {
        "locale": "en_US", "dir": "en/", "brand": "Poe2PriceCheck prices", "get": "Get the app", "intro": "About the app", "other_name": "한국어",
        "up": "Up today", "down": "Down today", "all": "All prices", "none": "None",
        "every": "All", "find": "Find by name", "no_match": "No matching name", "more": "Show all",
        "col_name": "Name", "col_trend": "Trend", "col_price": "Price", "day": "1 day", "days": "{0} days",
        "range": "{0}-day low–high", "range_tip": "Left end: low · right end: high · dot: now", "volume": "24h volume", "thin": "Low volume",
        "at": "As of {0}", "late": "Update delayed · {0} old", "n_hours": "{0} h", "n_days": "{0} days",
        "chart": "Price chart", "h24": "24 hours", "nums": "Values", "no_chart": "Not enough trades for a chart", "no_trade": "No trades",
        "when": "Time", "low": "low", "high": "high", "now": "now",
        "story": {"low": "The current {low} is the lowest of the last {span}. The high was {high} on {high_at}.",
                  "high": "The current {high} is the highest of the last {span}. The low was {low} on {low_at}.",
                  "past": "Over the last {span}, the low was {low} on {low_at} and the high was {high} on {high_at}.",
                  "same": "Unchanged at {low} over the last {span}."},
        "as": "In other currencies", "alike": "Similar items", "faq": "Questions",
        "rate": "Exchange rate", "rates": {"divine-orb": "1 Divine Orb = {0} Exalted Orbs", "chaos-orb": "1 Chaos Orb = {0} Exalted Orbs"},
        "busy": "Most traded", "busy_sub": "Share of 24h traded value", "search": "Search",
        "mix": "Emotion recipes", "mix_all": "Liquid emotion recipes", "own": "Emotions I have", "find_mix": "Find by name or effect", "no_mix": "No matching recipe",
        "col_cost": "Cost", "col_order": "Order", "col_passive": "Passive", "col_effect": "Effect", "from": "Recipe data",
        "band": "In game, press Ctrl+E on an item", "band_sub": "Gear prices too",
        "source": "Prices come from the trade records of the in-game Currency Exchange.",
        "fan": "Fan-made · " + NOTICE, "ask": "Contact",
        "lost_title": "Page not found", "lost": "This item isn't being traded right now, or the address has changed", "home": "Back to prices",
        "unit": {"exalted": "ex", "divine": "div", "chaos": "chaos"},
    },
}
AMOUNTS = {"ko": ((4, "만"), (8, "억")), "en": ((3, "K"), (6, "M"), (9, "B"))}        # 거래량을 묶는 단위 (10의 몇 제곱)
FULL = {"ko": {"divine": "신성", "exalted": "엑잘", "chaos": "카오스"}, "en": {"divine": "Divine", "exalted": "Exalted", "chaos": "Chaos"}}
OWN = {"divine-orb": "divine", "exalted-orb": "exalted", "chaos-orb": "chaos"}      # 이 품목에는 자기 자신으로 본 값을 적지 않는다


# ---------- 숫자와 시각의 글 (자릿수는 프로그램과 같다)

def fixed(v, digits):
    return Decimal(repr(float(v))).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP)


def trimmed(number):
    text = f"{number:,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def short(v):
    """값 하나: 100 이상은 정수, 10 이상은 소수 한 자리, 1 이상은 두 자리, 그 아래는 세 자리. 0.01 보다 작으면 앞의 두 숫자 (엑잘티드 오브 0.0034 신성)."""
    if v >= 1e15:
        return f"{v:.3g}"
    if v >= 100:
        return f"{round(v):,}"
    digits = 1 if v >= 10 else 2 if v >= 1 else 3
    if 0 < v < 0.01:
        digits = 1 - math.floor(math.log10(v))
    return trimmed(fixed(v, digits))


def label(v, low, high):
    """그래프의 눈금: 최저와 최고가 같은 글이 될 만큼 폭이 작으면 폭이 보이는 자릿수로 적는다."""
    if low < high and short(low) == short(high):
        digits = max(0, min(8, math.ceil(-math.log10((high - low) / 2) - 1e-9) + 1))
        return f"{fixed(v, digits):,f}"
    return short(v)


def amount(count, lang):
    """거래량: 만 개부터 묶어 적는다 ("9,870" "1.2만" "123만" "1.2억", 영어는 "12.3K" "1.2M"). 묶은 수는 100 이상이면 정수, 아니면 소수 한 자리까지."""
    if count >= 1e15:
        return f"{count:.3g}"
    count, steps = fixed(count, 0), AMOUNTS[lang]
    if count < 10000:
        return trimmed(count)
    for n, (size, name) in enumerate(steps):
        part = count.scaleb(-size)
        part = fixed(part, 0 if part >= 100 else 1)
        if n + 1 == len(steps) or part < 10 ** (steps[n + 1][0] - size):        # 반올림해서 다음 단위가 찼으면 그 단위로 적는다
            return trimmed(part) + name


class Word(str):
    """글의 틀에 넣는 말. 틀에 {이름:이/가} 로 적으면 말끝에 맞는 조사를 붙인다: 받침이 있으면 앞엣것, 없으면 뒤엣것. "으로/로" 는 ㄹ 받침에도 "로" 다 (엑잘로)."""

    def __format__(self, tails):
        if not tails:
            return str(self)
        closed, opened = tails.split("/")
        final = (ord(self[-1]) - ord("가")) % 28 if "가" <= self[-1:] <= "힣" else 0
        return self + (closed if final and not (final == 8 and opened == "로") else opened)


def change(percent):
    """변화율: "+370%", "-92%", "+3.2%". 절댓값 10 미만은 소수 한 자리까지. 값이 남아 있는데 "-100%"라고 하지 않는다. 모르면 None."""
    if percent is None:
        return None
    size = abs(round(percent, 6))
    tenth = fixed(size, 1)
    text = trimmed(tenth) if tenth < 10 else trimmed(fixed(min(size, 99) if percent < 0 else size, 0))
    return "0%" if text == "0" else ("+" if percent > 0 else "-") + text + "%"


def part_text(percent):
    """차지하는 몫: 10 이상은 정수, 그 아래는 소수 한 자리. 1% 가 안 되면 "<1%" 로만 적는다."""
    return "<1%" if percent < 1 else trimmed(fixed(percent, 0 if percent >= 10 else 1)) + "%"


def way(text):
    """글의 방향: 오름 u · 내림 d · 그대로거나 모르면 z."""
    return "u" if text and text[0] == "+" else "d" if text and text[0] == "-" else "z"


def moved(first, last):
    return change((last / first - 1) * 100)


def moment(t, lang):
    if lang == "en":
        return f"{MONTHS[t.month - 1]} {t.day}, {t:%H:%M} UTC"
    t += KST
    return f"{t.month}월 {t.day}일 {t.hour}시" + (f" {t.minute}분" if t.minute else "")


def day_text(t, lang, whole=False):
    """날짜: "12/24", whole 이면 "12월 24일". 영어는 늘 "Dec 24"."""
    if lang == "en":
        return f"{MONTHS[t.month - 1]} {t.day}"
    t += KST
    return f"{t.month}월 {t.day}일" if whole else f"{t.month}/{t.day}"


def hour_text(t, lang):
    return f"{t:%H:%M}" if lang == "en" else f"{(t + KST).hour}시"


def span_text(days, ui):
    return ui["day"] if days == 1 else ui["days"].format(days)


def age_text(age, ui):
    hours = int(age.total_seconds() // 3600)
    return ui["n_hours"].format(hours) if hours < 48 else ui["n_days"].format(hours // 24)


# ---------- 자료 읽기

def good(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def cells(values, count):
    """칸 수를 맞춘다: 모르는 값 · 0 이하 · 셀 수 없는 값은 None, 모자란 앞 칸도 None."""
    kept = [float(v) if good(v) and v > 0 else None for v in (values or [])][-count:]
    return [None] * (count - len(kept)) + kept


def read_time(text):
    try:
        t = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(datetime.timezone.utc) if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)


def read_item(raw):
    """쓸 수 있는 품목이면 정리한 것, 아니면 None (품목 하나가 이상해도 나머지 쪽은 만든다)."""
    slug = raw.get("slug")
    ko, en = (str(raw.get(k) or "").strip() for k in LANGS)
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or not (ko or en):
        return None
    if not good(raw.get("price")) or raw["price"] <= 0:
        return None
    item = {"slug": slug, "ko": ko or en, "en": en or ko, "cat": raw.get("cat") if raw.get("cat") in CATS else "other",
            "unit": str(raw.get("unit") or "exalted"), "price": float(raw["price"]),
            "w": cells(raw.get("w"), DAYS + 1), "d": cells(raw.get("d"), HOURS + 1)}
    for key in ("divine", "exalted", "volume"):
        item[key] = float(raw[key]) if good(raw.get(key)) and raw[key] > 0 else None
    item["thin"] = raw.get("thin") is True          # 거래가 적어 값이 흔들린다: 최저 · 최고와 견주지 않는다
    for key in ("day", "week"):
        item[key] = float(raw[key]) if good(raw.get(key)) else None
    icon = raw.get("icon")
    item["icon"] = icon if isinstance(icon, str) and icon.startswith(ICON_HOST) and not re.search(r"[\s\"'<>]", icon) else None
    # 7일 변화에 실제로 든 날수. 앞쪽 날의 자료가 없으면 있는 만큼으로 셈하고 날수를 함께 적는다 ("3일 +12%" — 프로그램과 같다)
    known = [i for i, v in enumerate(item["w"]) if v is not None]
    item["days"] = DAYS - known[0] if len(known) > 1 else 0
    if item["days"] < DAYS:
        item["week"] = (item["w"][known[-1]] / item["w"][known[0]] - 1) * 100 if item["days"] else None
    return item


def read_uses(text):
    """쓰임 한 줄의 표: 주소에 쓰는 이름 → {"ko", "en"}. 한 줄에 셋(탭으로 나눔), # 로 시작하는 줄은 머리글."""
    rows = (line.split("\t") for line in text.splitlines() if line and line[0] != "#")
    return {row[0]: dict(zip(LANGS, row[1:])) for row in rows if len(row) == 3}


def mixes(table, items):
    """액체 감정 조합을 재료가 같은 것끼리 모아 재료 값이 낮은 차례로: [(재료의 번호 셋, 합계 {"price", "unit"}, 조합들)].
    한 묶음의 조합은 넣는 차례만 다르고 값이 같다. 재료 하나라도 값을 모르면 합계는 None 이고 맨 뒤에 놓는다. 적는 단위는 품목과 같다: 신성 1개보다 낮으면 엑잘."""
    known, sets = {i["slug"]: i for i in items}, {}
    stock = [known.get(slug) for slug, *_ in table["liquids"]]
    for row in table["rows"]:
        sets.setdefault(tuple(sorted(row[0])), []).append(row)

    def cost(key, name):
        worth = [(stock[n] or {}).get(name) for n in key]
        return math.fsum(worth) if all(worth) else None

    found = []
    for key, rows in sets.items():
        divine, exalted = cost(key, "divine"), cost(key, "exalted")
        total = {"price": exalted, "unit": "exalted"} if divine and divine < 1 and exalted else {"price": divine, "unit": "divine"} if divine else None
        found.append((divine or math.inf, key, total, sorted(rows, key=lambda r: r[0])))
    return [(key, total, rows) for _, key, total, rows in sorted(found, key=lambda x: x[:2])]


class Board:
    """prices.json 하나를 읽어 정리한 것."""

    def __init__(self, data, now=None):
        self.updated = read_time(data.get("updated"))
        self.now = now or datetime.datetime.now(datetime.timezone.utc)
        self.items, self.dropped, seen = [], [], set()
        for raw in data.get("items") or []:
            item = read_item(raw) if isinstance(raw, dict) else None
            if item is None or item["slug"] in seen:
                self.dropped.append(raw.get("slug") if isinstance(raw, dict) else raw)
                continue
            seen.add(item["slug"])
            self.items.append(item)
        league = data.get("league") or {}
        self.league = {"ko": league.get("ko") or league.get("id") or None, "en": league.get("id") or None}
        self.days = max((i["days"] for i in self.items), default=0)     # 표의 추이가 담는 날수: 자료가 있는 만큼만 가로를 쓴다
        self.chaos = next((i["exalted"] for i in self.items if i["slug"] == "chaos-orb"), None)
        for lang in LANGS:                                              # 같은 이름이 둘이면 다른 언어의 이름을 붙이고, 그것도 같으면 번호를 붙인다
            names, used = Counter(i[lang] for i in self.items), Counter()
            pairs = Counter((i["ko"], i["en"]) for i in self.items)
            for i in self.items:
                name = i[lang]
                if names[name] > 1:
                    used[name] += 1
                    alone = i["ko"] != i["en"] and pairs[i["ko"], i["en"]] == 1
                    name = f'{name} ({i["en" if lang == "ko" else "ko"]})' if alone else name if used[name] == 1 else f"{name} ({used[name]})"
                i["name_" + lang] = name

    @property
    def age(self):
        return self.now - self.updated if self.updated else None

    def of(self, cat):
        """그 종류의 품목 (cat 이 없으면 모두)."""
        return [i for i in self.items if cat in (None, i["cat"])]

    def movers(self, up, count, cat=None):
        moved_items = [i for i in self.of(cat) if way(change(i["day"])) == ("u" if up else "d")]
        return sorted(moved_items, key=lambda i: -i["day"] if up else i["day"])[:count]

    def busy(self, cat=None):
        """거래액(지금 값 x 24시간 거래량)이 큰 차례로 [(품목, 그 종류에서 차지하는 몫 %)]. 거래량을 모르는 것은 빠진다."""
        worth = [(i, i["divine"] * i["volume"]) for i in self.of(cat) if i["divine"] and i["volume"]]
        total = math.fsum(w for _, w in worth)
        return sorted(((i, w / total * 100) for i, w in worth), key=lambda pair: -pair[1]) if 0 < total < math.inf else []

    def alike(self, item, count):
        """비슷한 품목: 같은 종류에서 영어 이름의 낱말을 나눠 가진 것(드문 낱말일수록 무겁게)부터, 그다음은 값이 가까운 것."""
        if not hasattr(self, "_words"):
            self._words = {i["slug"]: set(re.findall(r"[a-z]{3,}", i["en"].lower())) - {"the", "and", "for"} for i in self.items}
            self._common = Counter(w for words in self._words.values() for w in words)
        mine = self._words[item["slug"]]
        place = {i["slug"]: n for n, i in enumerate(self.items)}

        def rank(other):
            shared = mine & self._words[other["slug"]]
            return -round(sum(math.log(len(self.items) / self._common[w]) for w in shared), 6), abs(place[other["slug"]] - place[item["slug"]])

        same = [i for i in self.items if i is not item and i["cat"] == item["cat"]]
        rest = [i for i in self.items if i is not item and i["cat"] != item["cat"]] if len(same) < count else []
        return (sorted(same, key=rank) + sorted(rest, key=rank))[:count]


# ---------- 글의 틀

def fill(text, values):
    """글의 틀을 채운다 (texts.json 의 "_쓰는법"). 목록은 한 칸이 한 문장이고, 모르는 값(None)이 든 문장은 뺀다. 남은 것이 없으면 None."""
    kept = []
    for part in [text] if isinstance(text, str) else text or []:
        names = re.findall(r"\{(\w+)\}", part)
        if all(values.get(n) is not None for n in names):
            kept.append(re.sub(r"\{(\w+)\}", lambda m: str(values[m[1]]), part))
    return " ".join(kept) or None


def questions(entries, values):
    pairs = [(fill(e.get("q"), values), fill(e.get("a"), values)) for e in entries or []]
    return [(q, a) for q, a in pairs if q and a]


def esc(text):
    return html.escape(str(text), quote=True)


def render(template, values):
    """{{칸}} 은 특수 글자를 바꿔 넣고, {{&칸}} 은 이미 만든 HTML 을 그대로 넣는다. 모르는 칸이 있으면 멈춘다."""
    return re.sub(r"\{\{(&?)(\w+)\}\}", lambda m: values[m[2]] if m[1] else esc(values[m[2]]), template)


# ---------- 그래프

def spark(values, days):
    """표의 작은 추이 (98 x 30). 가로는 모든 품목이 같은 날수(days)를 쓴다 — 하루만 거래된 품목은 선이 없다."""
    points = [(i - DAYS + days, v) for i, v in enumerate(values) if v is not None and i >= DAYS - days]
    if len(points) < 2:
        return ""
    low, high = min(v for _, v in points), max(v for _, v in points)
    spots = [f"{round(x * 98 / days)} {round(28 - (v - low) / (high - low) * 26) if high > low else 15}" for x, v in points]
    return f'<svg viewBox="0 0 98 30"><path class="{way(moved(points[0][1], points[-1][1]))}" d="M{"L".join((spots[0], " ".join(spots[1:])))}"/></svg>'


def place(values):
    """최저(0)와 최고(100) 사이에서 지금(마지막 칸)의 자리. 표의 추이와 같은 칸을 쓴다. 아는 칸이 셋이 안 되면 None — 둘이면 늘 어느 한쪽 끝이다."""
    known = [v for v in values if v is not None]
    if len(known) < 3:
        return None
    low, high = min(known), max(known)
    return round((known[-1] - low) / (high - low) * 100) if high > low else 50


def ends(values):
    """(최저인 칸, 최고인 칸). 화면에 같은 글로 적히는 값은 같은 것으로 보고 가장 최근 칸을 고른다. 모두 같은 글이면 None."""
    known = [(i, v) for i, v in enumerate(values) if v is not None]
    low, high = min(v for _, v in known), max(v for _, v in known)
    write = lambda v: label(v, low, high)
    return None if write(low) == write(high) else tuple(max(i for i, v in known if write(v) == write(edge)) for edge in (low, high))


def story(values, times, span, unit, ui):
    """그래프 위의 한 문장: 그 기간의 최저와 최고가 언제 얼마였는가. times 는 칸마다의 때. 아는 칸이 셋이 안 되면 None."""
    known = [v for v in values if v is not None]
    if len(known) < 3:
        return None
    last, found = len(values) - 1, ends(values)
    low, high = found or (last, last)
    kind = "same" if not found else "low" if low == last else "high" if high == last else "past"
    write = lambda i: Word(f"{label(values[i], min(known), max(known))} {unit}")
    when = lambda i: Word(ui["now"] if i == last else times[i])
    return ui["story"][kind].format(span=span, low=write(low), high=write(high), low_at=when(low), high_at=when(high))


def chart(kind, values, texts, marks, unit, title, ui, say=None):
    """품목 쪽의 그래프 하나와 그 값 표. values 는 그릴 칸, texts 는 칸마다의 때, marks 는 아래에 적을 {칸: 글}, say 는 위에 적을 문장. 값이 둘이 안 되면 None."""
    known = [(i, v) for i, v in enumerate(values) if v is not None]
    if len(known) < 2:
        return None
    low, high, last = min(v for _, v in known), max(v for _, v in known), len(values) - 1
    top, bottom = 12, 88        # style.css 의 .hi · .lo 와 같다. 위아래의 빈 곳에 "최고" · "최저" 를 적는다
    spot = {i: (round(i * 100 / last, 2), round(bottom - (v - low) / (high - low) * (bottom - top), 2) if high > low else 50) for i, v in known}
    line = "L".join(f"{x:g} {y:g}" for x, y in spot.values())
    first_x, end_x, end_y = spot[known[0][0]][0], *spot[known[-1][0]]
    direction = way(moved(known[0][1], known[-1][1]))
    write = lambda v: label(v, low, high)
    scale = [("hi", high), ("lo", low)] if high > low else [("mid", high)]
    gutter = max(len(write(v)) for _, v in scale)
    grid = f"M0 {top}H100M0 {bottom}H100" if high > low else "M0 50H100"
    summary = f'{title}: {ui["low"]} {write(low)}, {ui["high"]} {write(high)}, {ui["now"]} {write(known[-1][1])} {unit}'
    rows = "".join(f"<tr><td>{esc(t)}</td><td>{esc(write(v) + ' ' + unit) if v is not None else esc(ui['no_trade'])}</td></tr>" for t, v in zip(texts, values))
    dates = "".join(f'<span style="left:{i * 100 / last:.4g}%">{esc(t)}</span>' for i, t in marks.items())
    peaks = [(name, *spot[i]) for name, i in zip(("low", "high"), ends(values) or ())]
    side = lambda x: ";--x:0%" if x < 4 else ";--x:-100%" if x > 96 else ""        # 양 끝에서는 그래프 안쪽으로 적는다
    tags = "".join(f'<span class="tag {name}" style="left:{x:g}%;top:{y:g}%{side(x)}">{esc(ui[name])}</span>' for name, x, y in peaks)
    spots = f'<path class="peak" d="{"".join(f"M{x:g} {y:g}h0" for _, x, y in peaks)}"/>' if peaks else ""
    return (
        f'<div class="chart {"w-week" if kind == "w" else "d-day"} {direction}">'
        f'<h3>{esc(title)}</h3>{f"<p>{esc(say)}</p>" if say else ""}'
        f'<div class="plot" style="--gut:{gutter}ch" data-y="{",".join(f"{spot[i][1]:g}" if i in spot else "" for i in range(len(values)))}">'
        f'<div class="area" role="img" aria-label="{esc(summary)}"><svg viewBox="0 0 100 100" preserveAspectRatio="none">'
        f'<defs><linearGradient id="g{kind}" x1="0" y1="0" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".28"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>'
        f'<path class="grid" d="{grid}"/><path fill="url(#g{kind})" d="M{line}V{bottom}H{first_x:g}Z"/><path class="line" d="M{line}"/>{spots}<path class="dot" d="M{end_x:g} {end_y:g}h0"/></svg>{tags}'
        + "".join(f'<span class="{c}">{esc(write(v))}</span>' for c, v in scale)
        + f'</div><div class="dates{" many" if len(marks) > 6 else ""}" aria-hidden="true">{dates}</div></div>'
        f'<details class="nums"><summary>{esc(ui["nums"])}</summary><table><thead class="sr"><tr><th scope="col">{esc(ui["when"])}</th><th scope="col">{esc(ui["col_price"])}</th></tr></thead><tbody>{rows}</tbody></table></details>'
        f"</div>")


# ---------- 쪽

class Site:
    def __init__(self, board, texts, base=BASE_URL, icons=False, web=WEB, uses=None, emotions=None):
        self.board, self.texts, self.icons, self.web, self.uses, self.emotions = board, texts, icons, pathlib.Path(web), uses or {}, emotions
        self.base = base.rstrip("/") + "/"
        self.open = set(texts.get("open") or [])        # 검색에 여는 품목. 비어 있으면 모두
        self.kinds = [c for c in CATS if len(board.of(c)) >= ENOUGH and all(c in (texts[lang].get("cat") or {}) for lang in LANGS)]        # 자기 쪽이 있는 종류
        self.template = {p.stem: p.read_text(encoding="utf-8") for p in (self.web / "templates").glob("*.html")}
        self.static = {p.name: p.read_bytes() for p in sorted((self.web / "static").iterdir()) if p.is_file()}
        self.stamp = {n: hashlib.sha256(b).hexdigest()[:8] for n, b in self.static.items()}        # 고친 뒤에는 옛 파일을 쓰지 않게 주소에 붙인다

    # -- 작은 조각

    def picture(self, item, size):
        if not self.icons or not item["icon"]:
            return ""
        return f'<img class="ic" src="{esc(item["icon"])}" alt="" width="{size}" height="{size}" loading="lazy" decoding="async" referrerpolicy="no-referrer">'

    def money(self, item, lang):
        unit = item["unit"]
        return f'{esc(short(item["price"]))} <i>{esc(UI[lang]["unit"].get(unit, unit))}</i>'

    def list_of(self, items, lang, root, parts=None):
        """품목의 목록: 이름 · 값 · 1일 변화. parts({주소에 쓰는 이름: 몫})를 주면 변화 대신 그 몫을 적는다."""
        rows = []
        for i in items:
            last = part_text(parts[i["slug"]]) if parts else change(i["day"])
            rows.append(f'<li><a href="{root}item/{i["slug"]}/"><span>{self.picture(i, 24)}{esc(i["name_" + lang])}</span><b>{self.money(i, lang)}</b><em class="{"z" if parts else way(last)}">{esc(last or "–")}</em></a></li>')
        return f'<ol class="list">{"".join(rows)}</ol>' if rows else f'<p class="none">{esc(UI[lang]["none"])}</p>'

    def time_line(self, lang, beside=None):
        """마지막 갱신 시각(과 그 옆에 둘 글), 3시간 넘게 낡았으면 그 사실. 만든 뒤에 낡은 것은 app.js 가 여는 때의 시각으로 다시 본다."""
        ui, t = UI[lang], self.board.updated
        if t is None:
            return ""
        late = self.board.age > datetime.timedelta(hours=LATE)
        words = esc(json.dumps([ui["late"], ui["n_hours"], ui["n_days"], LATE], ensure_ascii=False))
        return (f'<p class="at"><time datetime="{t:%Y-%m-%dT%H:%M:%SZ}">{esc(ui["at"].format(moment(t, lang)))}</time>{f"<span>{esc(beside)}</span>" if beside else ""}'
                f'<strong class="late" data-words="{words}"{"" if late else " hidden"}>{esc(ui["late"].format(age_text(self.board.age, ui))) if late else ""}</strong></p>')

    def answers(self, pairs, lang):
        if not pairs:
            return ""
        return (f'<section class="faq"><h2>{esc(UI[lang]["faq"])}</h2><div>'
                + "".join(f"<div><h3>{esc(q)}</h3><p>{esc(a)}</p></div>" for q, a in pairs) + "</div></section>")

    def rate(self, lang, root=""):
        """첫 쪽과 화폐 쪽의 환율 한 줄. 값을 모르는 것은 빠지고, 둘 다 모르면 줄이 없다."""
        ui, worth = UI[lang], {i["slug"]: i["exalted"] for i in self.board.items}
        said = [f'<a href="{root}item/{slug}/">{esc(text).replace("{0}", f"<b>{esc(short(worth[slug]))}</b>")}</a>' for slug, text in ui["rates"].items() if worth.get(slug)]
        return f'<p class="rate"><span>{esc(ui["rate"])}</span>{"".join(said)}</p>' if said else ""

    def common_values(self, lang):
        return {"updated": moment(self.board.updated, lang) if self.board.updated else None, "league": self.board.league[lang], "count": len(self.board.items)}

    def item_values(self, item, lang):
        unit = item["unit"]
        return dict(self.common_values(lang), ko=item["name_ko"], en=item["name_en"], price=short(item["price"]), unit=UI[lang]["unit"].get(unit, unit),
                    day=change(item["day"]), week=change(item["week"]) if item["days"] == DAYS else None)

    def item_words(self, item, lang):
        """품목 쪽의 글: 종류의 글 위에 special 에서 이 품목에 맞는 첫 줄을 덮어쓴다."""
        entries = self.texts[lang]["item"]
        special = next((s for s in self.texts[lang].get("special") or [] if re.search(s["match"], item["slug"])), {})
        return {**entries["other"], **entries.get(item["cat"], {}), **special}

    def cat_name(self, cat, lang):
        entries = self.texts[lang]["item"]
        return (entries.get(cat) or entries["other"])["name"]

    def kind_href(self, cat, root):
        """그 종류를 보이는 곳: 자기 쪽, 없으면 첫 쪽의 표를 그 종류로 거른 것. root 는 이 쪽에서 그 언어의 첫 쪽까지."""
        return f"{root}{cat}/" if cat in self.kinds else f"{root}#{cat}"

    def use(self, item, lang):
        """그 품목이 무엇을 하는지 한 줄. 모르면 빈 글."""
        return (self.uses.get(item["slug"]) or {}).get(lang) or ""

    def listed(self, item):
        return not self.open or item["slug"] in self.open

    # -- 액체 감정 조합

    def emotion(self, lang):
        """목걸이에 주입하는 감정 셋 → 붙는 패시브와 재료 값. 표는 재료가 같은 것끼리 한 묶음(tbody)이라, 차례만 바꾸면 나오는 것이 나란히 보인다."""
        ui, words, path, root, table = UI[lang], self.texts[lang]["emotion"], MIX + "/", "../", self.emotions
        values = dict(self.common_values(lang), count=len(table["rows"]))
        title, desc, site = fill(words["title"], values), fill(words["description"], values), self.texts[lang]["index"]["h1"]
        known, ko = {i["slug"]: i for i in self.board.items}, lang == "ko"
        names = [(k if ko else e).split()[-1] for _, k, e in table["liquids"]]        # 감정의 이름만 ("희석된 액체 진노" 의 진노). 열셋이 모두 다르다
        own = []
        for n, (slug, *full) in enumerate(table["liquids"]):
            item = known.get(slug)
            own.append(f'<a{f""" href="{root}item/{slug}/" """.rstrip() if item else ""} data-i="{n}" title="{esc(full[not ko])}">{esc(names[n])}<small>{self.money(item, lang) if item else "–"}</small></a>')
        rows = []
        for key, total, found in mixes(table, self.board.items):
            cells = [f'<td>{esc(" → ".join(names[n] for n in order))}</td><td{f""" title="{esc(en)}" """.rstrip() if ko else ""}>{esc(k if ko else en)}</td><td>{"<br>".join(map(esc, (ko_text if ko else en_text).split(chr(10))))}</td>'
                     for order, k, en, ko_text, en_text in found]
            rows.append(f'<tbody data-m="{" ".join(map(str, key))}"><tr><th scope="rowgroup" rowspan="{len(cells)}">{self.money(total, lang) if total else "–"}</th>' + "</tr><tr>".join(cells) + "</tr></tbody>")
        head = "".join(f'<th scope="col"{more}>{esc(ui[name])}</th>' for name, more in (("col_cost", ' data-sort="cost" aria-sort="ascending"'), ("col_order", ""), ("col_passive", ""), ("col_effect", "")))
        body = render(self.template["emotion"], {
            "home": root, "site": site, "cat_href": self.kind_href("currency", root), "cat_name": self.cat_name("currency", lang), "h1": fill(words["h1"], values), "time": self.time_line(lang),
            "lead": f'<p class="lead">{esc(fill(words["intro"], values))}</p>', "own": ui["own"], "liquids": "".join(own), "find": ui["find_mix"], "head": head, "rows": "\n".join(rows),
            "none": ui["no_mix"], "more": ui["more"], "from": ui["from"], "sources": " · ".join(f'<a href="{url}">{esc(name)}</a>' for name, url in SOURCES.items()),
            "band": ui["band"], "band_sub": ui["band_sub"], "get": ui["get"], "exe": EXE})
        trail = [(site, ""), *([(self.cat_name("currency", lang), "currency/")] if "currency" in self.kinds else []), (words["h1"], path)]
        return self.page(lang, path, title, desc, body, self.graph(lang, path, title, desc, trail), "mixes")

    # -- 바깥 틀

    def page(self, lang, path, title, desc, body, graph, kind="page", listed=True):
        """path 는 언어 폴더를 뺀 자리 ("" 첫 쪽, "omen/" 종류 쪽, "item/x/" 품목 쪽)."""
        ui, other = UI[lang], "en" if lang == "ko" else "ko"
        full = ui["dir"] + path
        up = "../" * full.count("/")                    # 이 쪽에서 out/ 까지
        words = {
            "robots": "" if listed else '\n<meta name="robots" content="noindex,follow">', "twins": self.twins(path) if listed else "",
            "lang": lang, "locale": ui["locale"], "title": title, "desc": desc, "base": self.base, "path": full,
            "root": up,
            "home": "../" * path.count("/") or "./", "brand": ui["brand"], "site": self.texts[lang]["index"]["h1"],
            "other_lang": other, "other_name": ui["other_name"], "other_href": (up + UI[other]["dir"] + path) or "./",
            "get": ui["get"], "exe": EXE, "intro": ui["intro"], "intro_url": INTRO + ui["dir"],
            "source": ui["source"], "fan": ui["fan"], "ask": ui["ask"], "issues": REPO + "/issues",
            "css": self.stamp["style.css"], "js": self.stamp["app.js"], "body": body, "kind": kind,
            "graph": json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"),
        }
        return render(self.template["page"], words)

    def twins(self, path):
        """다른 언어의 같은 쪽 (hreflang). 정해진 언어가 없는 사람에게는 영어 (소개 페이지와 같다)."""
        return "".join(f'<link rel="alternate" hreflang="{code}" href="{esc(self.base + UI[lang]["dir"] + path)}">\n' for code, lang in (("ko", "ko"), ("en", "en"), ("x-default", "en")))

    def graph(self, lang, path, title, desc, trail, kind="WebPage"):
        """검색 사이트가 읽는 자료. 화면에 있는 사실만 적는다 (별점 · 후기 · 판매 정보는 없다. 묻고 답하기는 구글이 더 보이지 않아 넣지 않는다)."""
        url = self.base + UI[lang]["dir"] + path
        page = {"@type": kind, "@id": url, "url": url, "name": title, "description": desc, "inLanguage": lang,
                "isPartOf": {"@type": "WebSite", "name": self.texts[lang]["index"]["h1"], "url": self.base + UI[lang]["dir"]}}
        if self.board.updated:
            page["dateModified"] = f"{self.board.updated:%Y-%m-%dT%H:%M:%SZ}"
        found = [page]
        if trail:
            found.append({"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": n + 1, "name": name, "item": self.base + UI[lang]["dir"] + where} for n, (name, where) in enumerate(trail)]})
        return found

    # -- 첫 쪽과 종류 쪽

    def movers(self, lang, root, count, cat=None):
        """오늘 오른 것과 내린 것. 변화를 아는 품목이 하나도 없으면 두지 않는다."""
        if all(i["day"] is None for i in self.board.of(cat)):
            return ""
        cards = "".join(f'<section class="card"><h2 class="{c}">{esc(UI[lang][key])}</h2>{self.list_of(self.board.movers(key == "up", count, cat), lang, root)}</section>' for key, c in (("up", "u"), ("down", "d")))
        return f'<div class="movers">{cards}</div>'

    def home(self, lang):
        ui, words = UI[lang], self.texts[lang]["index"]
        values = self.common_values(lang)
        title, desc = fill(words["title"], values), fill(words["description"], values)
        pairs = questions(words.get("faq"), values)
        lead = fill([p for p in words.get("intro", []) if "{updated}" not in p], values)        # 시각은 따로 크게 보인다
        body = render(self.template["home"], {
            "h1": fill(words["h1"], values), "lead": f'<p class="lead">{esc(lead)}</p>' if lead else "", "time": self.time_line(lang), "rate": self.rate(lang),
            "movers": self.movers(lang, "", MOVERS), "all": ui["all"], "band": ui["band"], "band_sub": ui["band_sub"], "get": ui["get"], "exe": EXE, "table": self.table(lang),
            "faq": self.answers(pairs, lang)})
        return self.page(lang, "", title, desc, body, self.graph(lang, "", title, desc, None), "home")

    def kind(self, cat, lang):
        """종류 하나의 쪽: 오늘 오른 것 · 내린 것, 거래가 많은 것, 그 종류의 표(이름 아래에 쓰임 한 줄)."""
        ui, words, path, root = UI[lang], self.texts[lang]["cat"][cat], cat + "/", "../"
        values = dict(self.common_values(lang), count=len(self.board.of(cat)))
        title, desc, site = fill(words["title"], values), fill(words["description"], values), self.texts[lang]["index"]["h1"]
        body = render(self.template["kind"], {
            "home": root, "site": site, "h1": fill(words["h1"], values), "time": self.time_line(lang), "rate": self.rate(lang, root) if cat == "currency" else "",
            "lead": f'<p class="lead">{esc(fill(words["intro"], values))}</p>',
            "movers": self.movers(lang, root, KIND_MOVERS, cat), "busy": self.busy(lang, root, cat), "all": ui["all"], "table": self.table(lang, cat, root),
            "band": ui["band"], "band_sub": ui["band_sub"], "get": ui["get"], "exe": EXE})
        return self.page(lang, path, title, desc, body, self.graph(lang, path, title, desc, [(site, ""), (self.cat_name(cat, lang), path)], "CollectionPage"), "kind")

    def busy(self, lang, root, cat):
        """그 종류에서 거래액이 큰 것과 그 몫. 위의 가는 막대 하나는 같은 차례의 몫이고 끝의 옅은 칸이 나머지다."""
        ui, found = UI[lang], self.board.busy(cat)[:BUSY]
        if not found:
            return ""
        parts = [p for _, p in found]
        bar = "".join(f'<i style="flex:{p:.4g}"></i>' for p in (*parts, max(0.0, 100 - math.fsum(parts))))
        return (f'<section class="card busy"><h2>{esc(ui["busy"])} <small>{esc(ui["busy_sub"])}</small></h2><div class="part" aria-hidden="true">{bar}</div>'
                f'{self.list_of([i for i, _ in found], lang, root, {i["slug"]: p for i, p in found})}</section>')

    def chips(self, lang, cat, root):
        """종류의 링크. 첫 쪽에서는 app.js 가 옮겨 가지 않고 그 자리에서 거른다 (data-c). 종류 쪽에서는 그 종류의 쪽으로 간다."""
        shown = {i["cat"] for i in self.board.items}
        links = [("", root or "./", UI[lang]["every"])] + [(c, "./" if c == cat else self.kind_href(c, root), self.cat_name(c, lang)) for c in CATS if c in shown]
        now = lambda c: "" if c != (cat or "") else ' aria-current="page"' if cat else ' aria-current="true"'
        mix = f'<a class="mix" href="{root}{MIX}/">{esc(UI[lang]["mix"])}</a>' if self.emotions else ""
        return "".join(f'<a href="{href}"{"" if cat else f""" data-c="{c}" """.rstrip()}{now(c)}>{esc(name)}</a>' for c, href, name in links) + mix

    def table(self, lang, cat=None, root=""):
        ui, board = UI[lang], self.board
        rows = []
        for i in board.of(cat):
            day, week = change(i["day"]), change(i["week"]) if i["days"] == board.days else None
            tail = f'<td class="{way(week)}">{week or "–"}</td>{self.range_cell(i, lang)}' if board.days > 1 else ""
            thin = f'<i class="thin">{esc(ui["thin"])}</i>' if i["thin"] and board.days < 2 else ""        # 새 리그의 첫날에는 최저~최고 칸이 없어 이름 아래에 적는다
            if cat:
                thin = f'<i class="use">{thin}{esc(self.use(i, lang))}</i>'
            sold = f'<td data-v="{i["volume"]:.6g}">{amount(i["volume"], lang)}</td>' if i["volume"] else "<td>–</td>"        # 줄은 묶어 적은 글이 아니라 실제 수로 세운다
            rows.append(f'<tr data-c="{i["cat"]}"><th scope="row"><a href="{root}item/{i["slug"]}/">{self.picture(i, 24)}{esc(i["name_" + lang])}</a>{thin}</th><td>{spark(i["w"], board.days)}</td>'
                        f'<td>{self.money(i, lang)}</td><td class="{way(day)}">{day or "–"}</td>{tail}{sold}</tr>')
        heads = [("name", ui["col_name"]), ("", ui["col_trend"] if board.days else ""), ("price", ui["col_price"]), ("day", ui["day"])]
        heads += [("week", ui["days"].format(board.days)), ("range", ui["range"].format(board.days))] if board.days > 1 else []
        more = {"price": ' aria-sort="descending"', "range": f' title="{esc(ui["range_tip"])}"'}
        head = "".join(f'<th scope="col"{f""" data-sort="{key}" """.rstrip() if key else ""}{more.get(key, "")}>{esc(text)}</th>' for key, text in heads + [("volume", ui["volume"])])
        kind = ' class="uses"' if cat else ""
        few = ' style="' + esc(f"--thin:'{ui['thin']}'") + '"' if board.days > 1 else ""        # 막대를 두지 않는 좁은 화면에서는 style.css 가 이 글을 이름 아래에 적는다
        return (f'<div class="tools"><div class="chips">{self.chips(lang, cat, root)}</div><input type="search" placeholder="{esc(ui["find"])}" aria-label="{esc(ui["find"])}" autocomplete="off" spellcheck="false"></div>'
                f'<div class="card sheet"><table id="all"{few}{kind}><thead><tr>{head}</tr></thead><tbody>\n' + "\n".join(rows) + f'\n</tbody></table><p class="none" hidden>{esc(ui["no_match"])}</p><button type="button" class="more" hidden>{esc(ui["more"])} <i></i></button></div>')

    def range_cell(self, item, lang):
        """최저와 최고 사이에서 지금의 자리를 보이는 막대. 글(37%)은 화면 낭독기와 app.js 의 줄 세우기가 읽는다."""
        spot = place(item["w"])
        if item["thin"]:
            return f'<td><i class="thin">{esc(UI[lang]["thin"])}</i></td>'
        return f'<td><u style="--p:{spot}%">{spot}%</u></td>' if spot is not None else '<td class="z">–</td>'

    # -- 품목 쪽

    def item(self, item, lang):
        ui, board = UI[lang], self.board
        words = self.item_words(item, lang)
        values, path, root = self.item_values(item, lang), f'item/{item["slug"]}/', "../../"
        title, desc = fill(words["title"], values), fill(words["description"], values)
        pairs = questions(words.get("faq"), values)
        lead = fill([p for p in words.get("intro", []) if "{updated}" not in p], values)
        name, unit, league = item["name_" + lang], values["unit"], values["league"]
        other = item["en" if lang == "ko" else "ko"]

        moves = [(ui["day"], change(item["day"])), (ui["days"].format(item["days"]), change(item["week"]) if item["days"] > 1 else None)]
        moves = "".join(f'<span>{esc(k)} <b class="{way(v)}">{esc(v)}</b></span>' for k, v in moves if v)

        own = OWN.get(item["slug"])
        chaos = item["exalted"] / board.chaos if item["exalted"] and board.chaos else None
        others = [(k, v) for k, v in (("divine", item["divine"]), ("exalted", item["exalted"]), ("chaos", chaos)) if v and k != own and k != item["unit"]]
        others = "".join(f"<div><dt>{esc(FULL[lang][k])}</dt><dd>{esc(short(v))}</dd></div>" for k, v in others)

        cat = item["cat"]
        trail = [(self.texts[lang]["index"]["h1"], ""), *([(self.cat_name(cat, lang), cat + "/")] if cat in self.kinds else []), (name, path)]
        use = self.use(item, lang) if words.get("use", True) else ""        # 소개 글이 이미 그 말인 품목에는 두지 않는다
        said = [esc(line) for line in use.split(" · ")] if use else []
        if self.emotions and item["slug"] in {slug for slug, *_ in self.emotions["liquids"]}:
            said.append(f'<a href="{root}{MIX}/">{esc(ui["mix_all"])}</a>')
        body = render(self.template["item"], {
            "home": root, "site": self.texts[lang]["index"]["h1"], "cat_href": self.kind_href(cat, root), "cat_name": self.cat_name(cat, lang),
            "use": f'<p class="use">{"<br>".join(said)}</p>' if said else "",
            "picture": self.picture(item, 48), "h1": fill(words["h1"], values), "other": other if other != item[lang] else "", "other_lang": "en" if lang == "ko" else "ko",
            "price": short(item["price"]), "unit": unit, "moves": moves, "lead": f'<p class="lead">{esc(lead)}</p>' if lead else "",
            "time": self.time_line(lang, league if league and league not in (lead or "") else None),        # 어느 리그의 값인지는 어느 품목 쪽에나 있다
            "chart": ui["chart"], "charts": self.charts(item, lang, unit),
            "as": f'<section class="card other"><h2>{esc(ui["as"])}</h2><dl class="as">{others}</dl></section>' if others else "",
            "up": self.side_movers(item, lang, root), "alike": ui["alike"], "alike_list": self.list_of(board.alike(item, ALIKE), lang, root),
            "faq": self.answers(pairs, lang), "band": ui["band"], "band_sub": ui["band_sub"], "get": ui["get"], "exe": EXE})
        return self.page(lang, path, title, desc, body, self.graph(lang, path, title, desc, trail), "one", self.listed(item))

    def side_movers(self, item, lang, root):
        found = [i for i in self.board.movers(True, SIDE_MOVERS + 1) if i is not item][:SIDE_MOVERS]
        return f'<section class="card up"><h2>{esc(UI[lang]["up"])}</h2>{self.list_of(found, lang, root)}</section>' if found else ""

    def charts(self, item, lang, unit):
        """날마다 한 칸인 그래프(길어야 7일)와 24시간 그래프. 날 그래프는 앞쪽의 빈 날을 잘라 내고 제목에도 남은 날수를 적는다. 24시간은 늘 25칸을 다 쓴다."""
        ui, t, thin = UI[lang], self.board.updated or self.board.now, item["thin"]
        ago = lambda **k: t - datetime.timedelta(**k)
        say = lambda values, times, span: None if thin else story(values, times, span, unit, ui)
        when = [ago(hours=HOURS - i) for i in range(HOURS + 1)]
        day = chart("d", item["d"], [f"{day_text(x, lang)} {hour_text(x, lang)}" for x in when],
                    {i: hour_text(when[i], lang) for i in range(0, HOURS + 1, 6)}, unit, ui["h24"], ui, say(item["d"], [moment(x, lang) for x in when], ui["h24"]))
        count = 0 if day and item["days"] == 1 else item["days"]        # 어제와 오늘 두 점뿐이면 24시간 그래프와 같은 말이라 하나만 둔다
        when, name = [ago(days=count - i) for i in range(count + 1)], span_text(count, ui)
        cells = item["w"][DAYS - count:]
        week = chart("w", cells, [day_text(x, lang) for x in when], {i: day_text(x, lang) for i, x in enumerate(when)}, unit, name, ui, say(cells, [day_text(x, lang, True) for x in when], name))
        if not week and not day:
            return f'<p class="none">{esc(ui["no_chart"])}</p>'
        tabs = ""
        if week and day:
            tabs = f'<div class="tabs"><button type="button" data-k="w">{esc(name)}</button><button type="button" data-k="d">{esc(ui["h24"])}</button></div>'
        few = " · ".join([ui["thin"]] + ([f'{ui["volume"]} {amount(item["volume"], lang)}'] if item["volume"] else []))
        few = f"<p>{esc(few)}</p>" if thin else ""
        return f'<div class="charts{" two" if tabs else ""}">{tabs}{few}{week or ""}{day or ""}</div>'

    # -- 없는 쪽 (깃허브 페이지는 없는 주소 어디서나 이 파일을 보이므로 이 쪽만 전체 주소를 쓴다)

    def lost(self):
        ui, found = UI["ko"], [i for i, _ in self.board.busy()[:BUSY]]
        words = {f"{key}_{lang}": UI[lang][key] for lang in LANGS for key in ("lost_title", "lost", "home", "find", "search")}
        busy = {"busy_" + lang: f'<section class="card"><{h}>{esc(UI[lang]["busy"])}</{h}>{self.list_of(found, lang, self.base + UI[lang]["dir"])}</section>' if found else "" for lang, h in zip(LANGS, ("h2", "h3"))}
        return render(self.template["404"], {"base": self.base, "css": self.stamp["style.css"], "brand": ui["brand"], **words, **busy})

    def sitemap(self):
        stamp = f"<lastmod>{self.board.updated:%Y-%m-%dT%H:%M:%SZ}</lastmod>" if self.board.updated else ""
        paths = [UI[lang]["dir"] + p for p in [""] + [c + "/" for c in self.kinds] + ([MIX + "/"] if self.emotions else []) + [f'item/{i["slug"]}/' for i in self.board.items if self.listed(i)] for lang in LANGS]
        return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                + "".join(f"<url><loc>{esc(self.base + p)}</loc>{stamp}</url>\n" for p in paths) + "</urlset>\n")

    def pages(self):
        """{out 아래의 자리: 글} 모두."""
        made = {"404.html": self.lost(), "sitemap.xml": self.sitemap(), "robots.txt": f"User-agent: *\nAllow: /\n\nSitemap: {self.base}sitemap.xml\n"}
        for lang in LANGS:
            made[UI[lang]["dir"] + "index.html"] = self.home(lang)
            for cat in self.kinds:
                made[f'{UI[lang]["dir"]}{cat}/index.html'] = self.kind(cat, lang)
            if self.emotions:
                made[f'{UI[lang]["dir"]}{MIX}/index.html'] = self.emotion(lang)
            for i in self.board.items:
                made[f'{UI[lang]["dir"]}item/{i["slug"]}/index.html'] = self.item(i, lang)
        return made


def write(site, out):
    """쪽을 쓰고, 이번에 없는 옛 품목 쪽과 종류 쪽은 지운다 (item/<이름>/index.html 과 <종류>/index.html 만. 다른 파일은 건드리지 않는다)."""
    out = pathlib.Path(out)
    pages = site.pages()
    for where, text in pages.items():
        file = out / where
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8", newline="\n")
    (out / "static").mkdir(parents=True, exist_ok=True)
    for name, data in site.static.items():
        (out / "static" / name).write_bytes(data)
    for lang in LANGS:
        root = out / UI[lang]["dir"]
        for file in (*(root / "item").glob("*/index.html"), *(root / name / "index.html" for name in (*CATS, MIX))):
            if file.is_file() and file.relative_to(out).as_posix() not in pages:
                file.unlink()
                if not any(file.parent.iterdir()):
                    file.parent.rmdir()
    return pages


def main(args=None):
    p = argparse.ArgumentParser(description="웹 시세판의 화면 만들기")
    p.add_argument("--out", default=str(WEB / "out"))
    p.add_argument("--base", default=os.environ.get("BASE_URL") or BASE_URL)
    p.add_argument("--icons", action="store_true", default=os.environ.get("ICONS") == "1", help="GGG 그림 서버의 품목 그림을 건다")
    p.add_argument("--now", help="지금으로 칠 시각 (시험용. 예: 2026-12-25T00:00:00Z)")
    a = p.parse_args(args)
    out = pathlib.Path(a.out)
    data = json.loads((out / "data" / "prices.json").read_text(encoding="utf-8"))
    if a.icons and (HERE / "icons.json").is_file():
        icons = json.loads((HERE / "icons.json").read_text(encoding="utf-8"))
        data["items"] = [{"icon": icons.get(i.get("slug")), **i} for i in data.get("items") or []]
    board = Board(data, read_time(a.now) if a.now else None)
    if not board.items:         # 빈 쪽을 올리면 있던 품목의 주소가 모두 사라진다. 먼저 만든 쪽을 그대로 두고 실패로 끝낸다
        sys.exit("품목이 하나도 없어 쪽을 만들지 않았다")
    uses = read_uses((HERE / "uses.txt").read_text(encoding="utf-8")) if (HERE / "uses.txt").is_file() else {}
    emotions = json.loads((HERE / "emotions.json").read_text(encoding="utf-8")) if (HERE / "emotions.json").is_file() else None
    site = Site(board, json.loads((HERE / "texts.json").read_text(encoding="utf-8")), a.base, a.icons, uses=uses, emotions=emotions)
    pages = write(site, out)
    size = lambda text: len(text.encode("utf-8")) / 1024
    biggest = max((size(t) for w, t in pages.items() if "item/" in w), default=0)
    kinds = max((size(t) for w, t in pages.items() if w.split("/")[-2:-1] and w.split("/")[-2] in site.kinds), default=0)
    print(f'쪽 {sum(w.endswith("index.html") for w in pages):,}개 · 품목 {len(board.items):,}종 · 첫 쪽 {size(pages["index.html"]):.0f}KB · 종류 쪽 {len(site.kinds)}종 최대 {kinds:.0f}KB · 품목 쪽 최대 {biggest:.0f}KB' + (f' · 감정 조합 {size(pages[MIX + "/index.html"]):.0f}KB' if emotions else ""))
    blank = [i["slug"] for i in board.items if not all(site.use(i, lang) for lang in LANGS)]
    if uses and blank:
        print(f"쓰임 글이 없는 품목 {len(blank)}개: {', '.join(blank[:20])}", file=sys.stderr)
    if board.dropped:
        print(f"뺀 품목 {len(board.dropped)}개 (이름 · 값 · 주소가 맞지 않음): {board.dropped[:10]}", file=sys.stderr)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
