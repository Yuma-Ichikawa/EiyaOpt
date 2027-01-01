"""Ready-made models in both interface languages. The text format keeps them readable."""

from __future__ import annotations

from functools import cache

from . import showcase
from .text import parse

# (id, symbol, Japanese title, summary, text, English title, summary, text)
_SOURCES = [
    (
        "production",
        "factory",
        "生産計画",
        "材料と時間の範囲で、何をいくつ作れば利益が最大になるか",
        """
max: 45 椅子 + 70 机 + 90 棚
木材: 2 椅子 + 5 机 + 6 棚 <= 300
作業時間: 3 椅子 + 2 机 + 5 棚 <= 240
塗装: 椅子 + 2 机 + 2 棚 <= 110
棚 <= 25
int 椅子, 机, 棚
""",
        "Production plan",
        "What to make, and how many, for the highest profit",
        """
max: 45 chair + 70 desk + 90 shelf
wood: 2 chair + 5 desk + 6 shelf <= 300
labor: 3 chair + 2 desk + 5 shelf <= 240
paint: chair + 2 desk + 2 shelf <= 110
shelf <= 25
int chair, desk, shelf
""",
    ),
    (
        "budget",
        "bag",
        "予算内の選択",
        "限られた予算で、効果の合計が最大になる施策を選ぶ",
        """
max: 40 広告 + 55 新機能 + 30 研修 + 25 展示会 + 48 改装 + 20 調査
予算: 30 広告 + 50 新機能 + 18 研修 + 22 展示会 + 45 改装 + 12 調査 <= 100
bin 広告, 新機能, 研修, 展示会, 改装, 調査
""",
        "Choose within a budget",
        "Pick the projects with the highest total value",
        """
max: 40 ads + 55 feature + 30 training + 25 expo + 48 renovation + 20 survey
budget: 30 ads + 50 feature + 18 training + 22 expo + 45 renovation + 12 survey <= 100
bin ads, feature, training, expo, renovation, survey
""",
    ),
    (
        "assignment",
        "people",
        "担当の割り当て",
        "人と仕事を 1 対 1 で組み合わせ、合計時間を最小にする",
        """
min: 9 青木・設計 + 4 青木・製作 + 7 青木・検査 + 6 石井・設計 + 5 石井・製作 + 3 石井・検査 + 5 上田・設計 + 8 上田・製作 + 6 上田・検査
青木: 青木・設計 + 青木・製作 + 青木・検査 = 1
石井: 石井・設計 + 石井・製作 + 石井・検査 = 1
上田: 上田・設計 + 上田・製作 + 上田・検査 = 1
設計: 青木・設計 + 石井・設計 + 上田・設計 = 1
製作: 青木・製作 + 石井・製作 + 上田・製作 = 1
検査: 青木・検査 + 石井・検査 + 上田・検査 = 1
bin 青木・設計, 青木・製作, 青木・検査, 石井・設計, 石井・製作, 石井・検査, 上田・設計, 上田・製作, 上田・検査
""",
        "Assign people to tasks",
        "Match people and tasks one to one in the least total time",
        """
min: 9 Ann_design + 4 Ann_build + 7 Ann_test + 6 Ben_design + 5 Ben_build + 3 Ben_test + 5 Cal_design + 8 Cal_build + 6 Cal_test
Ann: Ann_design + Ann_build + Ann_test = 1
Ben: Ben_design + Ben_build + Ben_test = 1
Cal: Cal_design + Cal_build + Cal_test = 1
design: Ann_design + Ben_design + Cal_design = 1
build: Ann_build + Ben_build + Cal_build = 1
test: Ann_test + Ben_test + Cal_test = 1
bin Ann_design, Ann_build, Ann_test, Ben_design, Ben_build, Ben_test, Cal_design, Cal_build, Cal_test
""",
    ),
    (
        "transport",
        "truck",
        "配送計画",
        "倉庫から店舗への輸送費を最小にする",
        """
min: 4 東倉庫・A店 + 6 東倉庫・B店 + 9 東倉庫・C店 + 5 西倉庫・A店 + 3 西倉庫・B店 + 7 西倉庫・C店
東倉庫の在庫: 東倉庫・A店 + 東倉庫・B店 + 東倉庫・C店 <= 120
西倉庫の在庫: 西倉庫・A店 + 西倉庫・B店 + 西倉庫・C店 <= 100
A店の需要: 東倉庫・A店 + 西倉庫・A店 >= 80
B店の需要: 東倉庫・B店 + 西倉庫・B店 >= 70
C店の需要: 東倉庫・C店 + 西倉庫・C店 >= 60
""",
        "Transport plan",
        "Ship from warehouses to stores at the lowest cost",
        """
min: 4 East_A + 6 East_B + 9 East_C + 5 West_A + 3 West_B + 7 West_C
East_stock: East_A + East_B + East_C <= 120
West_stock: West_A + West_B + West_C <= 100
A_demand: East_A + West_A >= 80
B_demand: East_B + West_B >= 70
C_demand: East_C + West_C >= 60
""",
    ),
    (
        "blend",
        "drop",
        "配合と献立",
        "必要な栄養を満たしながら、費用を最小にする",
        """
min: 60 ごはん + 90 豆腐 + 180 鶏むね + 120 野菜
エネルギー: 250 ごはん + 110 豆腐 + 160 鶏むね + 45 野菜 >= 700
たんぱく質: 4 ごはん + 10 豆腐 + 32 鶏むね + 2 野菜 >= 40
食物繊維: 2 ごはん + 1 豆腐 + 4 野菜 >= 8
塩分: 0.2 豆腐 + 0.6 鶏むね + 0.3 野菜 <= 2.5
ごはん <= 3
豆腐 <= 2
野菜 <= 3
""",
        "Blend or diet",
        "Meet every nutrient target at the lowest cost",
        """
min: 60 rice + 90 tofu + 180 chicken + 120 vegetables
energy: 250 rice + 110 tofu + 160 chicken + 45 vegetables >= 700
protein: 4 rice + 10 tofu + 32 chicken + 2 vegetables >= 40
fiber: 2 rice + 1 tofu + 4 vegetables >= 8
salt: 0.2 tofu + 0.6 chicken + 0.3 vegetables <= 2.5
rice <= 3
tofu <= 2
vegetables <= 3
""",
    ),
    (
        "facility",
        "building",
        "拠点の選択",
        "開設費と配送費の合計が最小になる拠点を選ぶ",
        """
min: 500 拠点A + 400 拠点B + 450 拠点C + 6 A・北 + 9 A・南 + 12 A・西 + 10 B・北 + 5 B・南 + 8 B・西 + 11 C・北 + 7 C・南 + 4 C・西
北の需要: A・北 + B・北 + C・北 = 60
南の需要: A・南 + B・南 + C・南 = 50
西の需要: A・西 + B・西 + C・西 = 40
拠点Aの能力: A・北 + A・南 + A・西 - 100 拠点A <= 0
拠点Bの能力: B・北 + B・南 + B・西 - 90 拠点B <= 0
拠点Cの能力: C・北 + C・南 + C・西 - 80 拠点C <= 0
bin 拠点A, 拠点B, 拠点C
""",
        "Choose locations",
        "Open the sites with the lowest fixed and delivery cost",
        """
min: 500 siteA + 400 siteB + 450 siteC + 6 A_north + 9 A_south + 12 A_west + 10 B_north + 5 B_south + 8 B_west + 11 C_north + 7 C_south + 4 C_west
north: A_north + B_north + C_north = 60
south: A_south + B_south + C_south = 50
west: A_west + B_west + C_west = 40
capacityA: A_north + A_south + A_west - 100 siteA <= 0
capacityB: B_north + B_south + B_west - 90 siteB <= 0
capacityC: C_north + C_south + C_west - 80 siteC <= 0
bin siteA, siteB, siteC
""",
    ),
    (
        "portfolio",
        "chart",
        "資産の配分",
        "目標の収益を守りながら、値動きの大きさを最小にする",
        """
min: 4 株式^2 + 1 債券^2 + 2.5 不動産^2 + 1.2 株式*不動産 - 0.4 株式*債券
配分の合計: 株式 + 債券 + 不動産 = 1
目標収益: 7 株式 + 2 債券 + 5 不動産 >= 4
""",
        "Portfolio",
        "Lowest variance for a target return",
        """
min: 4 stocks^2 + 1 bonds^2 + 2.5 property^2 + 1.2 stocks*property - 0.4 stocks*bonds
total: stocks + bonds + property = 1
target: 7 stocks + 2 bonds + 5 property >= 4
""",
    ),
    (
        "pricing",
        "tag",
        "価格の設定",
        "値段で売れ行きが変わる 2 つの商品の、利益が最大になる価格を決める",
        """
max: (赤 - 12) * 900 exp(0.01 青 - 0.05 赤) + (青 - 20) * 1400 exp(0.01 赤 - 0.05 青)
在庫: 900 exp(0.01 青 - 0.05 赤) + 1400 exp(0.01 赤 - 0.05 青) <= 420
10 <= 赤 <= 90
10 <= 青 <= 90
""",
        "Set prices",
        "Demand falls as prices rise. Find the two prices with the highest profit",
        """
max: (red - 12) * 900 exp(0.01 blue - 0.05 red) + (blue - 20) * 1400 exp(0.01 red - 0.05 blue)
stock: 900 exp(0.01 blue - 0.05 red) + 1400 exp(0.01 red - 0.05 blue) <= 420
10 <= red <= 90
10 <= blue <= 90
""",
    ),
]


@cache
def catalog(lang: str = "en", *, large: bool = False) -> list[dict]:
    """Templates with their parsed models, in display order. The large ones come first. They
    have too many rows to be read, by people or by assistants."""
    out = []
    for ident, symbol, *rest in _SOURCES:
        title, summary, source = rest[:3] if lang == "ja" else rest[3:]
        model = parse(source.strip(), title).model_dump()
        out.append(
            {"id": ident, "symbol": symbol, "title": title, "summary": summary, "model": model}
        )
    if not large:
        return out
    first = []
    for ident, symbol, *texts, build in showcase.MODELS:
        title, summary = texts[:2] if lang == "ja" else texts[2:]
        model = build(lang == "ja").model_dump()
        first.append(
            {"id": ident, "symbol": symbol, "title": title, "summary": summary, "model": model}
        )
    return first + out
