"""Ready-made models that are too long to write down row by row, in both languages."""

from __future__ import annotations

from .expressions import quicksum
from .model import Model
from .schema import Problem

_STOPS = [  # English, Japanese, kilometres east and north, crates, earliest and latest minute
    ("Bakery", "パン屋", 4, 15, 14, 0, 60),
    ("School", "学校", 9, 19, 22, 30, 90),
    ("Clinic", "診療所", 15, 17, 9, 0, 240),
    ("Museum", "美術館", 21, 19, 12, 60, 240),
    ("Station", "駅", 26, 14, 25, 0, 120),
    ("Hotel", "ホテル", 28, 8, 18, 0, 240),
    ("Harbour", "港", 24, 2, 30, 0, 240),
    ("Market", "市場", 17, 4, 27, 0, 80),
    ("Café", "カフェ", 12, 6, 7, 0, 240),
    ("Farm", "農園", 3, 2, 20, 0, 240),
    ("Library", "図書館", 2, 8, 11, 90, 240),
    ("Gym", "体育館", 20, 12, 8, 0, 240),
]
_ORDERS = [  # English, Japanese, minutes of cutting, welding and painting
    ("Gate", "門扉", (40, 50, 30)),
    ("Stairs", "階段", (60, 80, 40)),
    ("Shelf", "棚", (20, 30, 50)),
    ("Frame", "枠", (30, 60, 20)),
    ("Bench", "ベンチ", (50, 20, 40)),
]
_MACHINES = [("Cutting", "切断"), ("Welding", "溶接"), ("Painting", "塗装")]
_PEOPLE = [  # English, Japanese, wage per day, most days, days off
    ("Ann", "青木", 160, 4, (5, 6)),
    ("Ben", "石田", 140, 5, (1,)),
    ("Cho", "上田", 120, 4, (0,)),
    ("Dan", "江口", 110, 4, (2, 3)),
    ("Eva", "大野", 150, 5, (4,)),
    ("Finn", "加藤", 105, 4, (5,)),
]
_DAYS = [("Mon", "月"), ("Tue", "火"), ("Wed", "水"), ("Thu", "木"), ("Fri", "金"), ("Sat", "土"), ("Sun", "日")]  # fmt: skip
_NEED = (3, 3, 3, 3, 4, 4, 3)
_THINGS = [  # English, Japanese, kilograms
    ("Piano", "ピアノ", 210), ("Fridge", "冷蔵庫", 95), ("Sofa", "ソファ", 80), ("Washer", "洗濯機", 70),
    ("Bed", "ベッド", 65), ("Wardrobe", "たんす", 90), ("Desk", "机", 45), ("Books", "本", 120),
    ("Table", "食卓", 50), ("Bicycle", "自転車", 20), ("Tools", "工具", 85), ("Plants", "植木", 30),
]  # fmt: skip


def deliveries(ja: bool) -> Problem:
    """Three vans, with crates and opening times."""
    depot, arc, load, time = (
        ("倉庫", "区間", "積荷", "到着") if ja else ("Depot", "drive", "crates", "arrival")
    )
    names = [depot, *(s[ja] for s in _STOPS)]
    at = [(14, 11), *((s[2], s[3]) for s in _STOPS)]
    minutes = [[round(1.6 * ((a - c) ** 2 + (b - d) ** 2) ** 0.5) for c, d in at] for a, b in at]
    crates, n, room, stay = [0, *(s[4] for s in _STOPS)], len(names), 75, 6
    m = Model("配送ルート" if ja else "Delivery routes")
    x = {(i, j): m.binary(f"{arc}[{names[i]},{names[j]}]") for i in range(n) for j in range(n) if i != j}  # fmt: skip
    u = [None, *(m.var(f"{load}[{names[i]}]", lb=crates[i], ub=room) for i in range(1, n))]
    t = [None, *(m.var(f"{time}[{s[ja]}]", lb=s[5], ub=s[6]) for s in _STOPS)]
    words = ("出発", "到着", "台数") if ja else ("leave", "reach", "vans")
    for i in range(1, n):
        m.add(quicksum(x[i, j] for j in range(n) if j != i) == 1, f"{words[0]} {names[i]}")
        m.add(quicksum(x[j, i] for j in range(n) if j != i) == 1, f"{words[1]} {names[i]}")
        m.add(t[i] >= minutes[0][i] * x[0, i], f"{depot} → {names[i]}")
    m.add(quicksum(x[0, j] for j in range(1, n)) <= 3, words[2])
    for i in range(1, n):
        for j in range(1, n):
            if i == j:
                continue
            way, go = f"{names[i]} → {names[j]}", minutes[i][j] + stay
            m.add(u[i] + crates[j] - u[j] <= room * (1 - x[i, j]), f"{load} {way}")
            m.add(t[i] + go - t[j] <= (_STOPS[i - 1][6] + go) * (1 - x[i, j]), f"{time} {way}")
    return m.minimize(quicksum(minutes[i][j] * v for (i, j), v in x.items())).problem()


def workshop(ja: bool) -> Problem:
    """Orders that pass through three machines, one after the other."""
    start, first = ("開始", "順序") if ja else ("start", "first")
    m, late = Model("工場の予定" if ja else "Workshop schedule"), sum(sum(o[2]) for o in _ORDERS)
    s = {(o[ja], k): m.var(f"{start}[{o[ja]},{w[ja]}]", ub=late) for o in _ORDERS for k, w in enumerate(_MACHINES)}  # fmt: skip
    end = m.var("終了" if ja else "end")
    for o in _ORDERS:
        for k, length in enumerate(o[2]):
            after = s[o[ja], k + 1] if k < 2 else end
            m.add(s[o[ja], k] + length <= after, f"{o[ja]} {_MACHINES[k][ja]}")
    for k, machine in enumerate(_MACHINES):
        for a, one in enumerate(_ORDERS):
            for other in _ORDERS[a + 1 :]:
                i, j, where = one[ja], other[ja], machine[ja]
                y = m.binary(f"{first}[{i},{j},{where}]")
                m.add(s[i, k] + one[2][k] <= s[j, k] + late * (1 - y), f"{where}: {i} → {j}")
                m.add(s[j, k] + other[2][k] <= s[i, k] + late * y, f"{where}: {j} → {i}")
    return m.minimize(end).problem()


def week(ja: bool) -> Problem:
    """Enough people every day, at the lowest wages."""
    m = Model("シフト表" if ja else "Shift plan")
    days = [d[ja] for d in _DAYS]
    works = "出勤" if ja else "works"
    x = {
        (p[ja], d): m.binary(f"{works}[{p[ja]},{day}]")
        for p in _PEOPLE
        for d, day in enumerate(days)
        if d not in p[4]
    }
    for d, day in enumerate(days):
        m.add(quicksum(x[p[ja], d] for p in _PEOPLE if d not in p[4]) >= _NEED[d], day)
    for p in _PEOPLE:
        m.add(quicksum(x[p[ja], d] for d in range(7) if d not in p[4]) <= p[3], p[ja])
    wages = {p[ja]: p[2] for p in _PEOPLE}
    return m.minimize(quicksum(wages[name] * v for (name, _), v in x.items())).problem()


def moving(ja: bool) -> Problem:
    """As few trips as possible for everything in the flat."""
    trip, use, inside = ("便", "使う", "積む") if ja else ("trip", "use", "load")
    m, trips = Model("引っ越し" if ja else "Moving house"), range(1, 6)
    y = {k: m.binary(f"{use}[{trip} {k}]") for k in trips}
    x = {(a[ja], k): m.binary(f"{inside}[{a[ja]},{trip} {k}]") for a in _THINGS for k in trips}
    for a in _THINGS:
        m.add(quicksum(x[a[ja], k] for k in trips) == 1, a[ja])
    for k in trips:
        m.add(quicksum(a[2] * x[a[ja], k] for a in _THINGS) <= 250 * y[k], f"{trip} {k}")
    return m.minimize(quicksum(y.values())).problem()


# (id, symbol, Japanese title and summary, English title and summary, model)
MODELS = [
    ("routes", "truck", "配送ルート", "積載量と営業時間を守り、3 台の車の移動時間を最短にする",
     "Delivery routes", "Three vans, limited space, opening hours. Find the shortest drive", deliveries),
    ("schedule", "calendar", "工場の予定", "3 つの機械を順に通る注文を、最も早く終わらせる",
     "Workshop schedule", "Orders pass through three machines. Finish as early as possible", workshop),
    ("shifts", "people", "シフト表", "各日の必要人数を満たし、人件費を最小にする",
     "Shift plan", "Enough people every day, at the lowest wages", week),
    ("packing", "box", "引っ越し", "重さの限度を守り、往復の回数を最小にする",
     "Moving house", "Everything must go, in as few trips as possible", moving),
]  # fmt: skip
