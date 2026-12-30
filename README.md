<p align="center"><img src="packaging/icon.png" width="112" alt=""></p>

# EiyaOpt（えいやopt）

予算、時間、材料などの条件を入れると、いちばん良い計画を計算し、理由も説明するアプリです。Mac と Windows のアプリ、ブラウザ、Python、コマンドライン、そして Claude などの AI から使えます。計算は手元のコンピュータで行います。

[English](README.en.md)

![生産計画を解いた Studio の画面](docs/images/studio.png)

## 始める

### アプリ

[リリース](https://github.com/Yuma-Ichikawa/EiyaOpt/releases)から、Mac は `.dmg`、Windows は `-setup.exe` をダウンロードします。まだリリースがない場合は、[Actions](https://github.com/Yuma-Ichikawa/EiyaOpt/actions) の最新の成功した CI から、お使いの OS のアプリを取得できます（GitHub へのログインが必要です）。

署名のない評価版のため、初回だけ確認が必要です。Mac では一度開いて閉じた後、「システム設定」→「プライバシーとセキュリティ」で「このまま開く」を選びます。Windows では「詳細情報」→「実行」を選びます。

### Python 3.11 以上

```bash
python -m pip install "eiyaopt[studio] @ git+https://github.com/Yuma-Ichikawa/EiyaOpt"
eiyaopt serve --open
```

## できること

- **テンプレートから始める** 生産計画、予算の配分、担当の割り当て、配送、献立、拠点選び、予約、資産配分の 8 種類。
- **表で直す** 数字を変えるとすぐに計算し直します。Excel の表も貼り付けられます。数式や JSON でも書けます。
- **理由を読む** 余裕のない条件、限度を増やす効果、改善の余地を文章で示します。
- **解けないときも進める** どの限度をどれだけ緩めれば解けるかを提案します。
- **試す** つまみを動かすと、限度を変えたときの結果がすぐ分かります。値がほぼ同じ別の案も探せます。
- **比べる** 条件を変えた結果を並べたり、数字を 1 つ動かして変化をグラフで見たりできます。
- **つなぐ** Excel の読み書き、HTML レポート、Jupyter、PuLP、HTTP API に対応します。[連携の一覧](docs/integrations.md)
- **AI に頼む** MCP で Claude、Cursor、VS Code などから呼び出せます。[設定方法](docs/ai.md)

返す答えは必ず、元のモデルで条件と値を検算しています。最適と証明できた答えは「最適」、証明が終わっていない答えは「実行可能」と区別します。

## モデルの書き方

```
# 週次生産
max: 45 椅子 + 70 机
木材: 2 椅子 + 5 机 <= 100
作業: 3 椅子 + 2 机 <= 90
int 椅子, 机
```

```bash
eiyaopt solve examples/bakery.eiya
```

Python では次のように書きます。

```python
from eiyaopt import Model

m = Model("週次生産")
chairs, desks = m.integer("椅子", ub=100), m.integer("机", ub=100)
m.add(2 * chairs + 5 * desks <= 100, "木材")
m.add(3 * chairs + 2 * desks <= 90, "作業")

rush = m.binary("特急便")
m.indicator(rush, chairs + desks <= 20)  # 特急便なら合計 20 個まで
m.maximize(45 * chairs + 70 * desks + 100 * rush)

r = m.solve(time_limit=10)
print(r.status, r.objective, r.values)  # optimal 1760 ...
```

最大カットや QUBO を解くなら `"eiyaopt[qqa]"` を入れます。[QQA](https://github.com/Yuma-Ichikawa/QQA4CO) が CPU と GPU で探索します。絶対値、最大・最小、折れ線、変数の積も書けます。PuLP のプログラムは、解く行を変えるだけで移行できます。

```python
from eiyaopt.pulp_solver import EiyaOptSolver  # pip install "eiyaopt[pulp]"

problem.solve(EiyaOptSolver(timeLimit=60))
```

## どれくらい速いか

### 素朴に書いたモデル

スケジューリング、詰め込み、巡回、グラフの分割は、教科書どおりの式で書くと汎用ソルバーが苦手とする形になります。EiyaOpt は式から構造を読み取り、適した解法に切り替えます。書き手は何も指定しません。

<!-- STRUCTURED -->

### 一般の整数計画

<!-- BENCHMARK -->

どちらも Apple M2 での計測で、条件と全結果は [benchmarks/README.md](benchmarks/README.md) にあります。Gurobi とは比較していません。評価版の契約が結果の公表を制限しているためです。ライセンスをお持ちの環境では、同じスクリプトで比べられます。

## 詳しく

| 知りたいこと | 文書 |
| --- | --- |
| AI との接続 | [docs/ai.md](docs/ai.md) |
| 計算の仕組みと対象外の問題 | [docs/architecture.md](docs/architecture.md) |
| ほかのアプリとの連携 | [docs/integrations.md](docs/integrations.md) |
| GPU と Google Colab | [docs/gpu.md](docs/gpu.md) |
| サーバー、予約した計算、アプリの配布 | [docs/operations.md](docs/operations.md) |
| 画面のデザイン仕様 | [docs/design-system.md](docs/design-system.md) |
| 計測の方法と全結果 | [benchmarks/README.md](benchmarks/README.md) |
| 0.1.0 の研究報告 | [docs/EiyaOpt-Research.md](docs/EiyaOpt-Research.md) |
| 変更履歴、開発の手引き | [CHANGELOG.md](CHANGELOG.md)、[AGENTS.md](AGENTS.md) |

## ライセンス

配布条件は未定です。決まるまで、著作権者がすべての権利を留保します。アプリに含まれる第三者のソフトウェアの条件は、同梱の `THIRD_PARTY_NOTICES.txt` にあります。
