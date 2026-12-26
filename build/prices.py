"""웹 시세판의 자료(out/data/prices.json)를 만든다. 파이썬 3.10 이상, 표준 라이브러리만.

    python -X utf8 prices.py                       없는 시간대만 받아 자료를 만든다 (깃허브 액션이 한 시간에 한두 번)
    python -X utf8 prices.py --always              새로 받은 것이 없어도 만든다
    python -X utf8 prices.py --offline             받지 않고 가진 것으로만 만든다
    python -X utf8 prices.py --raw <폴더>          받아 둔 원본 응답(<시각>.txt)을 캐시에 넣고 만든다 (시험용, 받지 않는다)
    python -X utf8 prices.py --offline --names <원래 이름표> --make-names names.txt
                                                   원래 이름표에서 가진 자료에 나온 품목만 뽑는다. names.txt 에 이미 있던 품목은 남긴다

원본은 GGG 가 공개하는 게임 안 화폐 거래소의 거래 기록 하나뿐이다 (한 시간에 파일 하나, 끝난 시간대의 것은 바뀌지 않는다).
값의 규칙은 아래의 상수와 Board 에 적혀 있다. Poe2PriceCheck 프로그램이 보여 주는 값과 같다.
"""
import argparse, collections, concurrent.futures, email.utils, gzip, http.client, json, math, os, re, sys, time, unicodedata
import urllib.error, urllib.request, zlib

AGENT = "poe2-prices/1.0"        # 요청에 붙이는 이름: 도구 이름과 판만. 사람 이름이나 메일은 넣지 않는다
FEED = "https://web.poecdn.com/api/currency-exchange/poe2/%d"
HERE = os.path.dirname(os.path.abspath(__file__))
HOUR, DAY = 3600, 86400

DIVINE, EXALTED, CHAOS = "Currency/CurrencyModValues", "Currency/CurrencyAddModToRare", "Currency/CurrencyRerollRare"
PREFIX = "Metadata/Items/"

# 값의 규칙
RECENT = 6                       # 지금 값: 가장 최근 시간대 수
DAYS = 7                         # 7일 그래프
CELLS = 25                       # 24시간 그래프: 24시간 전 … 지금
ENOUGH, FEWEST = 20, 10          # 넉넉한 거래: 거래액(신성) · 개수
ASTRAY = 3                       # 평소 값에서 이 배수 넘게 벗어난 거래는 뺀다
REACH = 2                        # 한 시각의 값에 더하는 앞뒤 시간대 수
LOOK = 6                         # 한 시각의 평소 값을 재는 앞쪽 · 뒤쪽 시간대 수
LEAST = 3                        # 하루에 적어도 이만큼의 시간에는 거래가 있어야 싣는다
FEW = 30                         # 거래가 적은 품목: 24시간에 오간 것이 이만큼(개)이 안 되거나 ENOUGH(신성)어치가 안 된다
HUGE = 1e300                     # 한 시간에 오간 수가 이보다 크면 잘못 적힌 것이다 (더하고 나누다 무한대가 된다)

LANES = 4                        # 한꺼번에 받는 수
TRIES = 6                        # 한 번 돌 때 이만큼 실패하면 그만 묻는다 (이미 나간 것까지 많아야 아홉)
MOST = 64 << 20                  # 응답 하나의 한도 (푼 크기)
KEEP, DENSE = 9 * DAY, 2 * DAY   # 캐시: 9일 지난 것은 지우고, 이틀 지난 것은 7일 그래프에 드는 0·6·12·18시만 남긴다
ALARM = 6                        # 쪽에 있는 값이 이만큼(시간) 묵으면 실패로 끝나 알린다. 새 값을 올릴 때까지 한 번만


# ---- 시간대 (시작 시각, unix 초. 모두 새것부터) ----------------------------------------

def finished(now):
    """그 시각에 이미 끝나 있는 가장 최근 시간대."""
    return int(now) - int(now) % HOUR - HOUR


def recent_hours(newest):
    return [newest - i * HOUR for i in range(RECENT)]


def slot_hours(newest, day):
    """7일 그래프의 day 일 전 칸: 그 시각의 앞뒤 12시간에 드는 0·6·12·18시(UTC) 넷."""
    last = newest - day * DAY + DAY // 2
    last -= last % (6 * HOUR)
    return [last - i * 6 * HOUR for i in range(4)]


def last_hours(newest):
    """24시간 그래프: 스물다섯 칸과, 첫 칸의 값에 드는 앞의 두 시간, 거기서 잘못 넣은 거래를 가리려고 보는 여섯 시간."""
    return [newest - i * HOUR for i in range(CELLS + REACH + LOOK)]


def wanted_hours(newest):
    """필요한 시간대 전부 (57개 안팎). 새것부터."""
    return list(dict.fromkeys(last_hours(newest) + [start for day in range(1, DAYS + 1) for start in slot_hours(newest, day)]))


# ---- 원본 응답 → 품목별 합계 -----------------------------------------------------------

def number(value):
    try:
        value = float(value) if type(value) in (int, float) else -1
    except OverflowError:                    # 자릿수가 너무 많은 정수
        value = -1
    if not 0 <= value < math.inf:
        raise ValueError("셀 수 없는 숫자")
    return value


def refuse(text):
    raise ValueError("셀 수 없는 숫자 " + text)


def public(league):
    """비공개 리그("이름 (PL12345)")는 남기지도 적지도 않는다. 사람이 지은 이름이다."""
    return bool(league) and not re.search(r"\(PL\d+\)\s*$", league) and league.isprintable()


def read_hour(body, start):
    """
    원본 응답을 {리그: {번호: 합계 일곱}} 으로 줄인다. 합계 = 신성과 바꾼 개수 · 그때 오간 신성 · 엑잘 둘 · 카오스 둘 · 모든 상대와 바꾼 개수.
    수가 터무니없이 큰 품목은 뺀다.
    청한 시간대의 끝난 자료가 아니면 (HTML · 잘린 것 · 진행 중인 것 · 모양이 바뀐 것) ValueError.
    """
    data = json.loads(body, parse_constant=refuse)
    if not isinstance(data, dict) or data.get("next_change_id") != start + HOUR or not isinstance(data.get("markets"), list):
        raise ValueError("그 시간대의 끝난 자료가 아니다")
    leagues = {}
    for market in data["markets"]:
        league, volume = (market.get("league"), market.get("volume_traded")) if isinstance(market, dict) else (None, None)
        if not isinstance(league, str) or not isinstance(volume, dict):
            raise ValueError("모양이 다르다")
        pair = [(key[len(PREFIX):] if key.startswith(PREFIX) else key, number(count)) for key, count in volume.items()]
        if len(pair) != 2 or not (pair[0][1] and pair[1][1]) or not public(league):
            continue
        items = leagues.setdefault(league, {})
        for (item, count), (other, paid) in (pair, pair[::-1]):
            tally = items.setdefault(item, [0.0] * 7)
            tally[6] += count
            for at, unit in ((0, DIVINE), (2, EXALTED), (4, CHAOS)):
                if other == unit:
                    tally[at] += count
                    tally[at + 1] += paid
    return {league: {item: tally for item, tally in items.items() if sum(tally) < HUGE} for league, items in leagues.items()}


class Cache:
    """줄인 것을 시간대마다 파일 하나로 둔다 (<시각>.json.gz, 20KB 안팎). 읽을 수 없는 파일은 없는 것으로 친다 — 다시 받는다."""

    def __init__(self, folder):
        self.folder, self.hours, self.broken = folder, {}, 0
        for start in self.files():
            try:
                with gzip.open(self.path(start)) as file:
                    self.hours[start] = self.check(json.loads(file.read(), parse_constant=refuse), start)
            except (OSError, EOFError, ValueError, RecursionError, zlib.error):
                self.broken += 1

    def path(self, start):
        return os.path.join(self.folder, "%d.json.gz" % start)

    def files(self):
        """파일이 있는 시간대들."""
        names = os.listdir(self.folder) if os.path.isdir(self.folder) else []
        starts = [int(name[:-8]) for name in names if re.fullmatch(r"\d{1,12}\.json\.gz", name)]
        return sorted(start for start in starts if start % HOUR == 0)

    @staticmethod
    def check(data, start):
        if not isinstance(data, dict) or data.get("v") != 1 or data.get("start") != start or not isinstance(data.get("leagues"), dict):
            raise ValueError("다른 파일이다")
        for items in data["leagues"].values():
            if not isinstance(items, dict) or any(not isinstance(tally, list) or len(tally) != 7 for tally in items.values()):
                raise ValueError("모양이 다르다")
            if not all(sum(map(number, tally)) < HUGE for tally in items.values()):
                raise ValueError("셀 수 없는 숫자")
        return data["leagues"]

    def save(self, start, leagues):
        self.hours[start] = leagues
        text = json.dumps({"v": 1, "start": start, "leagues": leagues}, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        write_file(self.path(start), gzip.compress(text.encode("utf-8"), mtime=0))

    def tidy(self, limit):
        """
        다시 쓸 일이 없는 것과, limit 보다 뒤인 것(끝났을 리 없는 뒷날의 것)을 지운다.
        기한은 시계가 아니라 가진 것 가운데 가장 최근 것에서 잰다 — 시계가 틀려도 멀쩡한 자료를 지우지 않게.
        """
        newest = max((start for start in self.hours if start <= limit), default=0)
        for start in self.files():
            if start > limit or start < newest - KEEP or (start < newest - DENSE and start % (6 * HOUR)):
                os.remove(self.path(start))
                self.hours.pop(start, None)


def write_file(path, data):
    """쓰다 만 파일이 남지 않게 옆에 쓰고 바꾼다."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".tmp", "wb") as file:
        file.write(data)
    os.replace(path + ".tmp", path)


# ---- 받기 -------------------------------------------------------------------------

Answer = collections.namedtuple("Answer", "status date body")        # date = 응답에 적힌 서버 시각 (unix 초, 모르면 None)


def http_get(url):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            body = answer.read(MOST + 1)
            if answer.headers.get("Content-Encoding", "").lower() == "gzip":
                unzip = zlib.decompressobj(31)
                body = unzip.decompress(body, MOST + 1)
                if not unzip.eof:
                    raise ValueError("잘렸거나 너무 큰 응답")
            if len(body) > MOST:
                raise ValueError("너무 큰 응답")
            return Answer(answer.status, server_time(answer.headers), body)
    except urllib.error.HTTPError as error:
        with error:
            return Answer(error.code, server_time(error.headers), b"")


def server_time(headers):
    try:
        return int(email.utils.parsedate_to_datetime(headers.get("Date")).timestamp())
    except (TypeError, ValueError, OverflowError):
        return None


class Download:
    """
    없는 시간대만 받는다. 못 받은 것은 다음 번에 다시 묻는다.
    서버가 아플 때 요청이 불어나지 않게, 거절(403 · 429)을 받거나 실패가 TRIES 번 쌓이면 그 자리에서 그만 묻는다.
    before = 지난번까지 못 받은 시간대: 맨 뒤에, 물은 지 오래된 것부터 묻는다 (영영 없는 시간대 몇 개가 나머지를 막지 않게).
    single = 지난번에 거절당했다: 하나만 물어본다.
    trust = 이 컴퓨터의 시계가 맞다(깃허브의 컴퓨터): 가장 최근 시간대를 이미 받았으면 서버의 시각을 묻지 않는다.
    """

    def __init__(self, cache, get=http_get, clock=time.time, before=(), single=False, trust=False):
        self.cache, self.get, self.clock, self.before, self.single, self.trust = cache, get, clock, list(before), single, trust
        self.gaps = []                       # 응답에 적힌 서버 시각 − 이 컴퓨터의 시각
        self.refused = False
        self.asked, self.got, self.failed = set(), [], {}      # failed = 받지 못한 시간대 → 까닭

    def newest(self):
        """
        이미 끝난 시간대 가운데 가장 최근 것. 이 컴퓨터의 시계가 2분 넘게 어긋났으면 서버의 시각으로 센다.
        중간 서버에 남아 있던 응답에는 옛 시각이 적혀 있을 수 있다: 들은 것 가운데 가장 늦은 시각을 믿고, 제 시계로 가장 최근인 시간대를 이미 받았으면 그 시계는 앞선 것이 아니다.
        """
        mine, gap = finished(self.clock()), max(self.gaps, default=0)
        return mine if abs(gap) <= 120 or (gap < 0 and mine in self.cache.hours) else finished(self.clock() + gap)

    def hour(self, start):
        if start in self.cache.hours or start in self.asked or self.refused or len(self.failed) >= TRIES or (self.single and self.asked):
            return
        self.asked.add(start)
        try:
            answer = self.get(FEED % start)
            if answer.date is not None:
                self.gaps.append(answer.date - self.clock())
            if answer.status in (403, 429):
                self.refused = True
            if answer.status == 200:
                self.cache.save(start, read_hour(answer.body, start))
                self.got.append(start)
            else:
                self.failed[start] = str(answer.status)
        except (OSError, ValueError, RecursionError, http.client.HTTPException, zlib.error) as error:
            self.failed[start] = type(error).__name__

    def run(self):
        """필요한 시간대를 갖춘다. 돌려주는 것은 지금 이미 끝나 있는 가장 최근 시간대."""
        turn = {start: place for place, start in enumerate(self.before, 1)}
        for _ in range(4):                   # 이 컴퓨터의 시계가 틀렸으면 응답을 받은 뒤에 가장 최근 시간대가 바뀐다
            newest = self.newest()
            if newest not in self.cache.hours:
                self.hour(newest)
            elif not self.gaps and not self.trust:       # 이미 가진 시간대다. 시계가 뒤처진 것인지도 모르므로 가진 것 다음 것을 물어 서버의 시각을 듣는다
                self.hour(max(self.cache.hours) + HOUR)
            if self.newest() == newest:
                with concurrent.futures.ThreadPoolExecutor(LANES) as pool:
                    list(pool.map(self.hour, sorted(wanted_hours(newest), key=lambda start: turn.get(start, 0))))
            if self.newest() == newest:
                break
        if self.gaps:
            self.cache.tidy(max(newest, finished(self.clock())))
        return newest

    def missing(self, newest):
        """묻고도 받지 못한 시간대들. 물은 지 오래된 것부터."""
        wanted = set(wanted_hours(newest)) - set(self.cache.hours)
        return [start for start in [start for start in self.before if start not in self.asked] + sorted(self.failed) if start in wanted]


# ---- 값 매기기 -----------------------------------------------------------------------
# 거래(deal) 하나 = (시간대, 거래액(신성), 개수). 한 시간대에 바꾼 화폐마다 하나라 많아야 셋이다.

def each(paid, count):
    """1개 값. 셀 수 없으면 None."""
    value = paid / count if count > 0 else 0
    return value if 0 < value < math.inf else None


def pooled(deals):
    return each(sum(paid for _, paid, _ in deals), sum(count for _, _, count in deals))


def usual_price(deals):
    """평소 값: 거래된 개수의 가운데가 바꾼 값. 거래액으로 재면 크게 잘못 낸 거래가 제 편이 된다."""
    half, passed, price = sum(count for _, _, count in deals) / 2, 0, 0
    for price, count in sorted(((paid / count, count) for _, paid, count in deals), key=lambda one: one[0]):
        passed += count
        if passed >= half:
            break
    return price


def astray(deal, usual):
    price, limit = deal[1] / deal[2], ASTRAY * (1 + 1e-9)        # 꼭 세 배인 것은 벗어난 것이 아니다 (끝자리 오차)
    return price > usual * limit or price < usual / limit


def without_astray(deals):
    if len(deals) < 2:
        return deals
    usual = usual_price(deals)
    return [deal for deal in deals if not astray(deal, usual)]


def ample(paid, count):
    return paid >= ENOUGH * (1 - 1e-9) and count >= FEWEST


# 한 품목. 값은 모두 신성, 모르는 칸은 None. ample = 지금 값의 거래가 넉넉하다. day_ago = 24시간 전의 값 (그때의 거래가 넉넉하지 않으면 None). volume = 24시간 거래량(개)
Row = collections.namedtuple("Row", "now traded ample week day_ago day per_hour volume")


class Board:
    """한 리그의 시세. rows = 번호 → Row. 엑잘의 값을 낼 거래가 없으면 비어 있다."""

    def __init__(self, hours, newest, now, league):
        self.newest, self.now, self.league = newest, now, league
        self.trades = {start: leagues.get(league, {}) for start, leagues in hours.items() if start <= newest}
        self.recent, self.last = self.have(recent_hours(newest)), self.have(last_hours(newest))
        self.days = [self.have(slot_hours(newest, day)) for day in range(1, DAYS + 1)]
        every = self.recent + [start for day in self.days for start in day]
        held = sorted(set(every + self.last), reverse=True)
        self.week = [start for start in every if start >= now - DAYS * DAY]          # 지금 값에는 이레 안의 거래와 환율만
        between = self.have(last_hours(newest)[:CELLS + REACH])                      # 최근 여섯 시간에 거래가 없는 품목은 지난 하루의 사이 시간대까지 (앱의 24시간 그래프와 같은 스물일곱)
        self.quiet = [start for start in sorted(set(every + between), reverse=True) if start >= now - DAYS * DAY]
        self.week_units, self.quiet_units, self.cell_units, self.hour_units = (self.units(starts) for starts in (self.week, self.quiet, every, held))
        items = dict.fromkeys(item for start in held for item in self.trades[start]) if self.week_units else ()
        self.rows = {item: row for item, row in ((item, self.row(item)) for item in items) if row}

    def have(self, starts):
        return [start for start in starts if start in self.trades]

    def count(self, start, item):
        tally = self.trades[start].get(item)
        return tally[6] if tally else 0

    def average(self, starts, item):
        """한 시간에 바뀐 개수 (모든 상대). 받지 못한 시간대는 세지 않고, 받았는데 거래가 없던 시간대는 0 으로 센다."""
        return sum(self.count(start, item) for start in starts) / max(1, len(starts))

    def units(self, starts):
        """시간대 → (엑잘 1개, 카오스 1개)의 신성 값. 그 시간대에 모르면 서로 바꾼 것으로 잇고, 그것도 안 되면 가장 가까운 시간대의 값."""
        exalted, chaos = {}, {}
        for start in starts:
            ex, ch = self.trades[start].get(EXALTED, [0] * 7), self.trades[start].get(CHAOS, [0] * 7)
            e, c = each(ex[1], ex[0]), each(ch[1], ch[0])
            if e is None and c is not None:
                e = each(ex[5] * c, ex[4])
            if c is None and e is not None:
                c = each(ch[3] * e, ch[2])
            if e is not None:
                exalted[start] = e
            if c is not None:
                chaos[start] = c

        def at(known, start):
            return known[min(known, key=lambda other: (abs(other - start), -other))] if known else None
        return {start: (at(exalted, start), at(chaos, start)) for start in starts} if exalted else None

    def deals(self, start, item, units):
        tally = self.trades[start].get(item)
        if not tally:
            return []
        prices = (1,) + units[start]
        return [(start, tally[2 * i + 1] * one, tally[2 * i]) for i, one in enumerate(prices) if one and tally[2 * i + 1] * one > 0 and tally[2 * i] > 0]

    def row(self, item):
        per_hour, volume = self.average(self.recent, item), 24 * self.average([start for start in self.last if start > self.newest - DAY], item)
        if item == DIVINE:                   # 값을 재는 자 자신
            return Row(1, self.newest, True, [1 if day else None for day in reversed(self.days)] + [1], 1, [1] * CELLS, per_hour, volume)
        now, traded, steady = self.price_now(item)
        if now is None:
            return None
        week = [pooled(without_astray([deal for start in day for deal in self.deals(start, item, self.cell_units)])) for day in reversed(self.days)]
        sound = self.sound(self.last, item)
        day = [self.around(self.newest - i * HOUR, sound) for i in range(CELLS - 1, 0, -1)]
        before, steady_before = day[0]
        return Row(now, traded, steady, week + [now], before if steady_before else None, [value for value, _ in day] + [now], per_hour, volume)

    def price_now(self, item):
        """
        (지금 값, 마지막 거래의 시간대, 최근 여섯 시간의 거래만으로 넉넉한가). 최근 여섯 시간에 거래가 없으면 사이 시간대까지 보고 다시 낸다.
        엑잘은 늘 같은 시간대로 낸다 — 값을 엑잘로 적으므로, 엑잘이 움직이면 방금 거래된 품목의 값까지 움직인다.
        """
        found = self.price_of(item, self.week, self.week_units)
        return found if item == EXALTED or found[1] > self.newest - RECENT * HOUR else self.price_of(item, self.quiet, self.quiet_units)

    def price_of(self, item, starts, units):
        deals = []
        for start in starts:
            if deals and start < deals[0][0] - DAY:
                break
            deals += self.deals(start, item, units)
        hours = collections.OrderedDict()
        for start, paid, count in without_astray(deals):
            was = hours.get(start, (0, 0))
            hours[start] = (was[0] + paid, was[1] + count)
        paid = count = start = 0
        for start, (more, pieces) in hours.items():
            paid, count = paid + more, count + pieces
            if paid >= ENOUGH * (1 - 1e-9):
                break
        return each(paid, count), next(iter(hours), 0), ample(paid, count) and start > self.newest - RECENT * HOUR

    def sound(self, starts, item):
        """시간대 → 믿을 거래. 앞쪽 여섯 시간의 평소 값과도 뒤쪽 여섯 시간의 평소 값과도 크게 벗어난 것을 뺀다 (한쪽과 맞으면 값이 정말로 움직인 것이다)."""
        deals = {start: found for start, found in ((start, self.deals(start, item, self.hour_units)) for start in starts) if found}

        def usual(first, last):
            return usual_price([deal for start, found in deals.items() if first <= start <= last for deal in found])
        kept = {}
        for start, own in deals.items():
            before, after = usual(start - LOOK * HOUR, start), usual(start, start + LOOK * HOUR)
            kept[start] = [deal for deal in own if not (astray(deal, before) and astray(deal, after))]
        return kept

    @staticmethod
    def around(at, sound):
        """한 시각의 (값, 넉넉한가). 거래가 넉넉해질 때까지 앞뒤로 한 시간씩 넓힌다."""
        paid = count = 0
        for gap in range(REACH + 1):
            for start in dict.fromkeys((at - gap * HOUR, at + gap * HOUR)):
                for _, more, pieces in sound.get(start, ()):
                    paid, count = paid + more, count + pieces
            if ample(paid, count):
                return each(paid, count), True
        return each(paid, count), False

    @property
    def priceable(self):
        return EXALTED in self.rows and self.now - self.rows[EXALTED].traded < DAY and each(1, self.rows[EXALTED].now) is not None

    def lively(self, item):
        """
        쪽을 만들 만큼 거래되는가: 지난 24시간에서, 그 안에 처음 거래된 때부터 절반 이상의 시간에 거래가 있고 적어도 세 시간.
        처음 거래된 때부터 세므로 막 나온 품목은 세 시간이면 실린다. 점검 등으로 리그에 거래가 하나도 없던 시간은 세지 않는다.
        """
        day = [start for start in self.last if start > self.newest - DAY and self.trades[start]]
        traded = [start for start in day if self.count(start, item)]
        return len(traded) >= LEAST and 2 * len(traded) >= sum(1 for start in day if start >= traded[-1])

    def view(self, item):
        """
        prices.json 의 값 칸들. 셀 수 없이 크거나 작은 값이면 None.
        신성 1개보다 낮은 값은 엑잘로, 나머지는 신성으로. 신성은 엑잘로, 엑잘은 신성으로 (제 자신으로 재면 늘 1 이다).
        그래프의 칸은 그때의 엑잘 값으로 나눈다. 7일 그래프의 어제 칸은 24시간 전의 값이다 — 1일 변화 · 24시간 그래프의 처음과 같게.
        그때의 거래가 (엑잘로 적으면 엑잘의 거래도) 넉넉하지 않으면 다른 날처럼 그날 네 시간대의 값이다.
        """
        row, ex = self.rows[item], self.rows[EXALTED]
        exalted = each(row.now, ex.now)
        if exalted is None:
            return None
        in_exalted = item == DIVINE or (item != EXALTED and exalted < 1 / ex.now)
        used = (row, ex) if in_exalted else (row,)
        weeks = [list(one.week) for one in used]
        yesterday = all(one.day_ago is not None for one in used)
        if yesterday:
            for one, cells in zip(used, weeks):
                cells[-2] = one.day_ago
        week, day = (divide(*weeks), divide(row.day, ex.day)) if in_exalted else (weeks[0], row.day)
        first = next(i for i, value in enumerate(week) if value is not None)
        steady = yesterday and all(one.ample for one in used)
        view = {
            "unit": "exalted" if in_exalted else "divine",
            "price": digits(week[-1]), "divine": digits(row.now), "exalted": digits(exalted),
            "day": change(week[-2], week[-1]) if steady else None,
            "week": change(week[0], week[-1]) if first == 0 else None,
            "perHour": digits(row.per_hour, 4), "volume": digits(row.volume),
            "w": [digits(value) for value in week], "d": [digits(value) for value in day],
        }
        grown = change(week[first], week[-1])
        if 0 < first < DAYS and grown is not None:       # 이레가 안 된 리그나 품목: 값을 아는 첫날에 견준 변화
            view["since"] = {"days": DAYS - first, "change": grown}
        if row.volume < FEW * (1 - 1e-9) or row.volume * row.now < ENOUGH * (1 - 1e-9):         # 몇 사람의 거래로 값이 흔들린다
            view["thin"] = True
        return view


def divide(cells, units):
    return [None if value is None or one is None else each(value, one) for value, one in zip(cells, units)]


def digits(value, keep=6):
    """앞의 여섯 자리만. 딱 떨어지면 정수로."""
    if value is None:
        return None
    value = float("%.*g" % (keep, value))
    return int(value) if value == int(value) and value < 1e15 else value


def change(before, now):
    """몇 % 변했는가. 셀 수 없으면 None."""
    percent = (now / before - 1) * 100 if before else math.inf
    return round(percent, 4) + 0.0 if percent < math.inf else None             # + 0.0: -0.0 을 0.0 으로


# ---- 품목의 이름 · 주소 · 분류 ------------------------------------------------------------

CATEGORIES = (                               # 내부 번호의 앞부분 → 분류. 먼저 맞는 것
    ("omen", r"Currency/Omen"),
    ("essence", r"Currency/Currency(Lesser|Greater|Perfect|Corrupted|Conquerors\w+)?Essence"),
    ("rune", r"SoulCores/Rune"),
    ("soulcore", r"SoulCores/"),
    ("gem", r"Gems?/"),
    ("fragment", r"MapFragments/|Pinnacle/|Ultimatum/|Currency/\w+/\w*Key|Currency/Currency(Breach|Affliction|Ritual|Expedition)Shard"),
    ("currency", r"Currency/"),
)
LEAGUES = {                                  # 리그의 한국어 이름. 여기 없으면 영어 이름 그대로 적는다
    "Conquerors of Wraeclast": "레이클라스트의 정복자들", "Standard": "스탠다드", "Hardcore": "하드코어",
}
Name = collections.namedtuple("Name", "slug ko en")


def category(item):
    return next((name for name, start in CATEGORIES if re.match(start, item)), "other")


def slug_of(name):
    """주소에 쓸 글: Jeweller's → jewellers, Mórrigan → morrigan, 나머지 기호는 붙임표."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"['’‘]", "", plain.lower())).strip("-")


def name_rows(text):
    """이름표의 줄: 번호 · 거래소 id · 영어 이름 · 한국어 이름 (탭으로 나눔). 한 이름만 있으면 그것으로 둘 다 쓴다."""
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.split("\t")]
        if not line.startswith("#") and len(cells) == 4 and cells[0] and (cells[2] or cells[3]):
            yield cells[0], cells[2] or cells[3], cells[3] or cells[2]


def read_names(text):
    """
    번호 → Name. 주소는 그 시간에 무엇이 거래됐는지가 아니라 이름표만 보고 정한다 — 품목의 주소가 바뀌지 않게.
    영어 이름이 같으면 표의 첫 품목이 그 주소를 갖고, 나머지는 번호의 끝을 붙인다. 한국어 이름만 같으면 영어 이름을 붙여 가린다.
    """
    rows = {item: (en, ko) for item, en, ko in name_rows(text)}
    korean = collections.defaultdict(set)
    for en, ko in rows.values():
        korean[ko].add(en)
    names, used = {}, set()
    for item, (en, ko) in rows.items():
        slug = slug_of(en) or slug_of(item)
        if slug in used:
            slug += "-" + slug_of(item.split("/")[-1])
        while slug in used:
            slug += "-2"
        used.add(slug)
        names[item] = Name(slug, "%s (%s)" % (ko, en) if len(korean[ko]) > 1 else ko, en)
    return names


def web_names(text, items, kept=""):
    """
    원래 이름표(text)에서 items 에 든 품목만 담은 이름표. 먼저 뽑아 둔 것(kept)의 품목은 요즘 거래가 없어도 그 차례대로 두고 새것을 뒤에 붙인다 — 주소가 바뀌지 않게.
    머리의 허가 글(MIT)은 그대로 옮긴다.
    """
    rows, old = ({item: (en, ko) for item, en, ko in name_rows(table)} for table in (text, kept))
    chosen = {**old, **{item: names for item, names in rows.items() if item in items or item in old}}
    notice = [line for line in text.splitlines() if line.startswith("#")][1:]
    head = ["# 웹 시세판의 이름표: 화폐 거래소의 내부 번호 · (빈칸) · 영어 이름 · 한국어 이름. 새 품목은 맨 끝에 한 줄 더한다 (순서가 바뀌면 주소가 바뀔 수 있다)."]
    return "\n".join(head + notice + ["\t".join((item, "", en, ko)) for item, (en, ko) in chosen.items()]) + "\n"


# ---- 묶기 --------------------------------------------------------------------------

def busiest(hours):
    """거래가 있던 가장 최근 세 시간에 거래된 품목이 많은 리그부터. 점검으로 비어 있는 시간대는 건너뛴다."""
    size = collections.Counter()
    for start in sorted((start for start, leagues in hours.items() if leagues), reverse=True)[:3]:
        for league, items in hours[start].items():
            size[league] += len(items)
    return sorted(size, key=lambda league: (-size[league], league))


def pick(hours, now, league=None):
    """
    실을 시세: 정해 준 리그, 아니면 값을 매길 수 있는 리그 가운데 가장 붐비는 것. 새 리그가 옛 리그보다 붐비면 저절로 넘어간다.
    그 리그에 거래가 있던 마지막 시간대를 기준으로 낸다 — 점검으로 빈 기록이 이어질 때 묵은 값을 방금 것으로 적지 않게.
    """
    for name in [league] if league else busiest(hours):
        traded = [start for start, leagues in hours.items() if leagues.get(name)]
        board = Board(hours, max(traded), now, name) if traded else None
        if board and board.priceable:
            return board
    return None


def make(board, names):
    """(prices.json 의 내용, 이름을 모르는 번호들, 거래가 드물거나 값을 셀 수 없어 뺀 품목들)."""
    items, unknown, quiet = [], [], []
    for item in board.rows:
        view = board.view(item)
        if item not in names:
            unknown.append(item)
        elif view is None or not board.lively(item):
            quiet.append(names[item].en)
        else:
            name = names[item]
            items.append({"slug": name.slug, "ko": name.ko, "en": name.en, "cat": category(item), **view})
    items.sort(key=lambda one: (-one["divine"], one["slug"]))
    return {
        "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(board.newest + HOUR)),
        "league": {"id": board.league, "ko": LEAGUES.get(board.league, board.league), "en": board.league},
        "exaltedPerDivine": digits(1 / board.rows[EXALTED].now),
        "items": items,
    }, sorted(unknown), sorted(quiet)


def enough(count, board, last, pinned):
    """
    올릴 만한가: 품목이 있고, 지난번의 절반은 된다. 새 리그의 첫 몇 시간이나 자료를 조금밖에 못 받은 때에 먼저 올린 쪽을 지키려는 것이다.
    하루가 지나도 그만큼이면 그것이 지금의 모습이므로 올린다. 리그를 정해 주어(pinned) 바꾼 때는 견주지 않는다.
    """
    return count > 0 and (2 * count >= last["items"] or board.newest - last["newest"] >= DAY or (bool(pinned) and board.league != last["league"]))


def text_of(data):
    """품목마다 한 줄."""
    def one(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    head = "".join("%s:%s,\n" % (one(key), one(value)) for key, value in data.items() if key != "items")
    return "{%s\"items\":[\n%s\n]}\n" % (head, ",\n".join(one(item) for item in data["items"]))


def when(start):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(start))


# ---- 돌리기 -------------------------------------------------------------------------

# 다음 실행에 남기는 것 (캐시 폴더의 state.json): 마지막으로 만든 자료의 리그 · 품목 수 · 시간대, 묵었다고 알렸는가, 거절당했는가, 못 받은 시간대들
STATE = {"league": "", "items": 0, "newest": 0, "told": False, "refused": False, "missing": []}


def read_state(folder):
    """지난번에 남긴 것. 없거나 모양이 다르면 처음으로 친다."""
    try:
        with open(os.path.join(folder, "state.json"), encoding="utf-8") as file:
            kept = json.load(file)
    except (OSError, ValueError, RecursionError):
        kept = None
    same = isinstance(kept, dict) and all(type(kept.get(key)) is type(first) for key, first in STATE.items()) and all(type(start) is int for start in kept["missing"])
    return {key: kept[key] for key in STATE} if same else dict(STATE)


def tell(name):
    """깃허브 액션의 다음 단계에 알린다: save = 캐시를 남길 것, changed = 쪽을 만들어 올릴 것."""
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            file.write(name + "=true\n")


def main(argv=None, get=http_get, clock=time.time):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache", default=os.path.join(HERE, "..", "cache"), help="줄인 자료를 두는 폴더")
    parser.add_argument("--out", default=os.path.join(HERE, "..", "out", "data", "prices.json"))
    parser.add_argument("--names", help="이름표 (안 주면 이 파일 옆의 names.txt)")
    parser.add_argument("--league", default=os.environ.get("LEAGUE") or None, help="실을 리그 (안 주면 가장 붐비는 리그)")
    parser.add_argument("--always", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--raw")
    parser.add_argument("--make-names")
    args = parser.parse_args(argv)
    if args.make_names and not args.names:
        parser.error("--make-names 에는 원래 이름표를 --names 로 준다 (뽑아 둔 표에서 다시 뽑으면 새 품목이 들어오지 않는다)")
    cache = Cache(args.cache)
    with open(args.names or os.path.join(HERE, "names.txt"), encoding="utf-8") as file:
        names_text = file.read()

    for name in sorted(os.listdir(args.raw)) if args.raw else ():
        start = int(name.split(".")[0])
        if start not in cache.hours:
            with open(os.path.join(args.raw, name), "rb") as file:
                cache.save(start, read_hour(file.read(), start))
    if args.make_names:
        kept = ""
        if os.path.exists(args.make_names):
            with open(args.make_names, encoding="utf-8") as file:
                kept = file.read()
        table = web_names(names_text, {item for leagues in cache.hours.values() for items in leagues.values() for item in items}, kept)
        write_file(args.make_names, table.encode("utf-8"))
        print("이름표 %d줄 (전에는 %d줄): %s" % (len(read_names(table)), len(read_names(kept)), args.make_names))
        return 0

    local = bool(args.offline or args.raw)
    # 손으로 돌렸거나 실패한 실행을 다시 돌린 것이면 새로 받은 것이 없어도 만들어 올린다. 앞의 실행이 부른 것(CHAINED)은 예약과 같다
    chained = os.environ.get("CHAINED") == "true"
    by_hand = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and not chained
    always = args.always or local or by_hand or os.environ.get("GITHUB_RUN_ATTEMPT", "1") != "1"
    last, fresh = dict(STATE) if local else read_state(args.cache), always
    if local:
        now = max((start for start in cache.hours if start <= finished(clock())), default=0)
    else:
        download = Download(cache, get, clock, last["missing"], last["refused"], os.environ.get("GITHUB_ACTIONS") == "true")
        now = download.run()
        if last["newest"] > max(now, finished(clock())):         # 뒷날의 기록이다
            last = dict(STATE)
        if download.got:
            fresh = True
            tell("save")
        lost = ["%s %s" % (when(start), why) for start, why in download.failed.items() if start <= now]
        print("받은 시간대 %d개 · 받지 못한 것 %d개%s%s · 읽을 수 없던 파일 %d개"
              % (len(download.got), len(lost), " (%s)" % ", ".join(lost) if lost else "", " · 거절당함" if download.refused else "", cache.broken))

    data, board = None, pick({start: leagues for start, leagues in cache.hours.items() if start <= now}, now, args.league) if fresh else None
    if not fresh:
        print("새로 받은 것이 없어 먼저 것을 그대로 둔다")
    elif board is None:
        print("값을 매길 수 있는 자료가 없어 먼저 것을 그대로 둔다")
    else:
        data, unknown, quiet = make(board, read_names(names_text))
        late = (now - board.newest) // HOUR
        print("가장 최근 거래: %s%s" % (when(board.newest), " (%d시간 늦음)" % late if late else ""))
        print("리그 %s · 신성 1개 = %s 엑잘 · 품목 %d개" % (board.league, data["exaltedPerDivine"], len(data["items"])))
        print("거래가 드물거나 값을 셀 수 없어 뺀 품목 %d개: %s" % (len(quiet), ", ".join(quiet)))
        print("이름표에 없어 뺀 품목 %d개: %s" % (len(unknown), ", ".join(unknown)))
        if not enough(len(data["items"]), board, last, args.league):
            print("품목이 없거나 지난번(%d개)의 절반이 안 되어 먼저 것을 그대로 둔다" % last["items"])
            data = None

    code = 1 if always and not data else 0
    if not local:
        shown = board.newest if data else last["newest"]         # 쪽에 있게 될 값의 시간대
        old = now - shown >= ALARM * HOUR
        if old and not (last["told"] or always or chained):      # 앞의 실행이 부른 것은 실패해도 메일이 갈 사람이 없다: 예약으로 돈 실행이 알리게 남겨 둔다
            print("%s. 새 값을 올릴 때까지 다시 알리지 않는다" % ("쪽에 있는 값이 %d시간 묵었다" % ((now - shown) // HOUR) if shown else "아직 올린 것이 없다"))
            data, code = None, 1
        made = {"league": board.league, "items": len(data["items"]), "newest": board.newest} if data else {}
        state = {**last, **made, "told": old and (last["told"] or code == 1), "refused": download.refused, "missing": download.missing(now)}
        if state != last:
            write_file(os.path.join(args.cache, "state.json"), json.dumps(state, ensure_ascii=False).encode("utf-8"))
            tell("save")
    if data:
        write_file(args.out, text_of(data).encode("utf-8"))
        tell("changed")
    return code


if __name__ == "__main__":
    sys.exit(main())
