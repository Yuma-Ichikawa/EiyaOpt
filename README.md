# EiyaOpt（えいやopt）

日本語で計画を組み立て、最適化し、解の妥当性まで確認できる Python ライブラリと Web アプリです。線形計画と混合整数線形計画に対応します。バージョン 0.1.0 は単一組織向けの評価版です。

たとえば椅子と机の週次生産を計画するとき、材料と作業時間の範囲内で利益を最大にする組合せを求めます。Studio の表で係数を変えて再実行し、どの制約に余裕があるかを確認できます。

## 最初の 1 問

Python 3.12 推奨。仮想環境を有効にし、このディレクトリで実行します。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install ".[studio]"
eiyaopt serve
```

Windows PowerShell では有効化に `.\.venv\Scripts\Activate.ps1` を使います。ブラウザで [Studio](http://127.0.0.1:8000/) を開きます。最初のサンプルの解は製品 A が 60、製品 B が 40、利益は 4,900 です。A の目的係数を 45 から 50 に変え、Ctrl + Enter または ⌘ + Enter を押すと利益は 5,200 になります。履歴から変更前に戻せます。

Studio では表と JSON を切り替えられます。対応する 2 変数の LP には実行可能領域と最適点を表示します。右側の「制約の充足状況」で余裕を確認し、モデルと結果はそれぞれ JSON で保存できます。履歴はタブのメモリ内に直近 10 件まで残ります。再読込前に必要なデータを保存してください。

## Python で使う

```python
from eiyaopt import Model, verify

plan = Model("週次生産")
chairs = plan.integer("椅子")
desks = plan.integer("机")
plan.add(2 * chairs + 5 * desks <= 100, "木材")
plan.add(3 * chairs + 2 * desks <= 90, "作業時間")
plan.maximize(45 * chairs + 70 * desks)

r = plan.solve(time_limit=5)
if r.values and verify(plan.problem(), r.values).valid:
    print(r.status, r[chairs], r[desks], r.objective)  # optimal 22 11 1760
else:
    print(r.status, r.message)
```

CLI とライブラリだけなら `python -m pip install .` で使えます。変数には `var`、`integer`、`binary`、大きな和には `quicksum` を使います。先に存在する PuLP モデルは Python 3.12 以上で `python -m pip install ".[pulp]"` を実行し、`solve(from_pulp(lp_problem))` で読み込めます。目的関数の定数も保持します。PuLP オブジェクトに解を書き戻す機能はありません。

## コマンドライン

```bash
eiyaopt solve examples/cargo.json --json
eiyaopt solve examples/interval.json -o interval-result.json
eiyaopt check examples/interval.json interval-result.json
eiyaopt convert examples/production.lp > production.json
eiyaopt solve production.json --time-limit 30 --relative-gap 0 --engine highs
python examples/planning.py
```

| ファイル | 題材 | 自動選択 | 最適値 |
| --- | --- | --- | ---: |
| [cargo.json](examples/cargo.json) | 重量制限付きの選択 | knapsack | 22 |
| [assignment.json](examples/assignment.json) | 2人のシフト割当 | assignment | 5 |
| [interval.json](examples/interval.json) | 会議室の予約 | interval | 16 |
| [resource.json](examples/resource.json) | 資材の余りの最小化 | balance | 1 |
| [production.lp](examples/production.lp) | 週次生産 | highs | 1,760 |

`solve` は解があれば終了コード 0、求解エラーは 1、入力エラーは 2、解がない終了は 3 です。`feasible` も終了コード 0 なので、最適性が必要な処理は必ず `status` を確認します。`check` は元モデルとの一致を検算します。一般の最適性証明は扱いません。区間選択では上界の証明も検算します。

## 設計と実測

`auto` は制約と変数の構造を調べ、適用できる専用解法を選びます。汎用の LP・MILP には HiGHS を利用します。Gurobi は比較用の任意依存で、通常の求解には不要です。サーバーは外部 LLM を呼び出しません。

同じ EiyaOpt API で HiGHS に固定した場合と比較しました。小規模な合成 56 問を各 4 回実行し、全試行で最適解を得たのは自動選択が 56 問、固定時が 54 問でした。共通 54 問で「固定時の時間 ÷ 自動選択の時間」の中央値は 4.49 です。専用解法に向く 5 群を含む実験であり、汎用 MILP や Gurobi への優位は未検証です。

- [研究と測定結果](docs/EiyaOpt-Research.md) で選定理由、速度、未解決例、次の開発課題を確認できます。
- [モデルとエンジン](docs/architecture.md) に JSON、数値の扱い、選択条件、対象外の形式を記載しています。
- [運用手順](docs/operations.md) に Docker、認証、制限、障害対応、リリース条件をまとめました。
- [計測ガイド](benchmarks/README.md) と [全試行の記録](benchmarks/reports/) を同梱しています。

## リポジトリを変更する

| 場所 | 役割 |
| --- | --- |
| `src/eiyaopt/model.py`、`schema.py`、`io.py` | モデルの記述、入力形式、検証 |
| `src/eiyaopt/solver.py`、`engines/` | 構造認識、解法の切替、計算予算 |
| `native/knapsack.cpp` | 任意の C++17 拡張 |
| `src/eiyaopt/verify.py` | 元の上下限、整数性、各制約、目的値を検算 |
| `src/eiyaopt/studio/`、`server.py`、`_worker.py` | 画面、HTTP、計算プロセス |
| `tests/`、`scripts/` | 回帰試験、全列挙との照合、ブラウザ操作試験 |
| `benchmarks/`、`examples/` | 性能試験、検算、すぐ試せるモデル |
| `deploy/`、`.github/workflows/` | 実行依存のロックと CI |

```bash
python -m pip install -e ".[studio,pulp,dev]"
python -m pytest -q
ruff check .
ruff format --check .
python -m build
```

高速なナップサック処理には GCC または Clang と Python 開発ヘッダーを用意します。C++ 拡張をビルドできない場合は Python 実装が選択されます。配布ライセンスは未設定です。社外提供前に配布条件と依存ライブラリの表示義務を確認してください。
