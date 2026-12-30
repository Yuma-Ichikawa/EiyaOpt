# EiyaOpt の性能を測る

この文書には 3 種類の計測があります。[structured.py](structured.py) は素朴に定式化した組合せ問題、[compare.py](compare.py) は一般の整数計画を、HiGHS と SCIP（ライセンスがあれば Gurobi）と比べます。[run.py](run.py) は小さな合成問題で専用解法の効果を調べます。

条件はすべて Apple M2（8 コア、24 GB）、1 問 20 秒、各 1 回、目標ギャップ 0 です。EiyaOpt と HiGHS は 8 スレッド、SCIP は配布版の仕様により 1 スレッドです。

## 素朴に定式化した組合せ問題

どのソルバーにも同じ線形モデルを渡します。最大カットだけは、EiyaOpt に二次式を、ほかには標準的な線形化を渡します。EiyaOpt は行と係数だけから構造を認識します。

<!-- STRUCTURED-DETAIL -->

`jobshop-ft10` は Fisher と Thompson（1963）の 10×10 ジョブショップです。26 年間解けなかった問題として知られ、最適値は 930 です。

これらは専用解法が向く問題を選んだものです。一般の問題での速さを表すものではありません。

## 一般の整数計画

[MIPLIB 2017](https://miplib.zib.de/) の中小規模の問題から、調整用 17 問と報告用 18 問を先に分けました（[instances.json](instances.json)）。スレッドの配分は調整用だけで決めています。下の表は報告用の結果です。

<!-- SUMMARY -->

- **最適性まで証明** 制限時間内に証明を終え、公式の値とも一致した問題の数。
- **正しい解を取得** 元の行と整数条件で検算に合格した解がある問題の数。
- **公式の最良値との差** 差の絶対値を大きいほうの値で割った比率。解がなければ 100% とする。
- **時間の平均** 1 秒を加えた幾何平均。証明できなければ 20 秒とする。

<!-- DETAIL -->

### 読むときの注意

- 18 問は MIPLIB 全体の代表ではなく、1 回ずつの計測です。並列探索の時間は実行ごとに揺れます。小さな差を優劣とみなさないでください。
- 報告用の最初の実行で、`neos859080` の結果が返らない不具合が見つかりました。実行不可能の理由を調べる処理が原因でした。修正した後に全問を計測し直しています。
- 公式の一覧（v38）は `binkar10_1` の値を 6741.38 としています。これは整数条件の許容誤差を使った解の値です。[問題のページ](https://miplib.zib.de/instance_details_binkar10_1.html)が示す厳密な値 6742.2 を基準にしました。
- Gurobi とは比較していません。[評価版の契約](https://pypi.org/project/gurobipy/14.0.0/)が結果の公表を制限しているためです。

```bash
python -m pip install -e . pyscipopt
python benchmarks/structured.py --out benchmarks/reports/structured.json
python benchmarks/compare.py --set holdout --data ~/miplib --out benchmarks/reports/holdout.json
python scripts/render_benchmark.py
# ライセンスのある環境では --solvers eiyaopt,highs,scip,gurobi
```

## 専用解法の計測

同じ線形モデルを、問題の構造を判別する `auto` と、常に HiGHS を使う `highs` で解きます。両者とも EiyaOpt の Python API を通るため、専用解法に切り替える効果と自動判定のコストを調べられます。既定の合成問題は、動作確認と性能の回帰検出に向けた小規模セットです。

### 合成問題を実行する

リポジトリのルートで、EiyaOpt をインストールした Python を使います。

```sh
python -m pip install -e .
python benchmarks/run.py --out benchmarks/results.json
```

既定では 7 群 × 2 問 × 各 3 回 × 2 方式で 84 回を計測します。時間制限は 1 回 1 秒です。結果を保存するパスを指定すると、既存の結果を上書きします。過去の結果と比べる場合は保存先を変えてください。

| 群 | モデル | 比べるもの |
| --- | --- | --- |
| `uncorrelated` | 128 品目の 0–1 ナップサック。重量と利益は独立に 1～100 | 重量と利益に相関のない場合 |
| `correlated` | 同じ重量で、利益は重量＋10 | 利益が重量に強く依存する場合 |
| `subset_sum` | 同じ重量で、利益は重量と等しい | 容量をどこまで埋められるか |
| `assignment` | 28 人と 28 件の完全割当、費用は 1～1000 | 1 対 1 の割当の総費用最小化 |
| `interval` | 80 枠に 240 件の仕事、各仕事は連続する最大 12 枠を占有 | 重複を許さない区間選択 |
| `milp` | 二値・整数・連続変数を各 8 個、資源制約 12 本 | 汎用の混合整数問題 |
| `lp` | 上記 MILP の整数条件を外した連続緩和 | 汎用の線形問題 |

ナップサック 3 群の容量は総重量の半分を切り捨てた値です。5 群は専用解法が働きやすい構造を含みます。この構成での全体の順位を、汎用 MIP の順位に外挿できません。C++ 拡張の有無は JSON の `versions.native_knapsack` で確認できます。

### 手元の問題で調べる

`--glob` を 1 回以上指定すると合成問題がローカルの入力に置き換わります。パターンを引用符で囲んでください。同じ絶対パスを 1 回だけ取り込み、パス順に実行します。入力は EiyaOpt が読み込める線形モデルに限ります。拡張子は `.mps`、`.lp`、`.mps.gz`、`.lp.gz`、`.json` に対応します。

```sh
python benchmarks/run.py --glob 'data/**/*.mps' --glob 'data/*.lp' \
  --time-limit 60 --repeats 5 --out benchmarks/results-local.json
python benchmarks/run.py --glob 'examples/*.lp' --out benchmarks/results-example.json
```

データの自動取得は行いません。公開ベンチマークには [MIPLIB 2017 の 240 問](https://miplib.zib.de/set_benchmark.html) が使えます。比較前に対象問題、計算機、制限時間、比較指標を固定してください。元の MPS の解釈を検証するときは、[公式の解検証ツールと参照目的値](https://miplib.zib.de/download) を併用します。このスクリプトの検算対象は EiyaOpt が読み込んだ時点のモデルです。

### Gurobi を比較に加える

Gurobi を利用できる環境に `gurobipy` を別途導入し、`--gurobi` を指定します。ライセンス条件や扱えるモデルの規模を確認したうえで実行してください。既定の計測では Gurobi を呼び出しません。

```sh
python benchmarks/run.py --gurobi --instances 5 --repeats 6 \
  --time-limit 10 --seed 20261231 --out benchmarks/results-gurobi.json
```

Gurobi には共通モデルの変数種別、上下限、制約、目的方向、定数項を直接渡します。Python で変数と制約を 1 本ずつ追加する実装です。ライセンスの初期化に失敗するとコマンドは終了します。個々の問題の実行エラーは結果に残ります。

### 計測と読み方

- `--seed` の既定値は 20261231 です。各群の問題番号を 0 から数えて seed に加えます。各試行では、試行番号を 0 から数えて基準 seed に加え、全方式に同じ値を渡します。問題番号と試行番号で先頭の方式を巡回させます。反復数を方式数の倍数にすると各方式が先頭になる回数が揃います。
- ソルバーには 1 スレッド、相対 MIP ギャップ 0 を指定します。BLAS 等のライブラリの並列度は実行環境にも依存します。公平な測定には同じ CPU とメモリ割当を使い、同時に他の負荷をかけないでください。
- `wall_s` は共通モデルからの変換、求解、解の取り出しを含む経過秒数です。EiyaOpt の内部検算も含みます。ファイルの読込、依存ライブラリの事前インポート、Gurobi 環境の初期化、計測後の共通検算は除きます。時間制限は各方式にモデル変換の時間も含めて渡します。処理の終了確認や解の抽出などで超過し得るため、実測時間を残しています。強制終了する仕組みはありません。
- `solver_s` は取得できた場合だけ記録する HiGHS または Gurobi の内部計測秒数です。`reported_s` は各 API の返した時間です。計測範囲が違うため表は `wall_s` に統一しています。
- 各試行の `requested` は指定した方式、`engine` は実行したエンジンです。速度を比較する前に解の個数と妥当性を読みます。`optimal` 列は全試行で検算を通った最適解があり、判定に矛盾がない問題数を全入力数で割った表示です。`runs` 列は試行単位の件数です。実行可能解のみの `feasible`、解を得られず制限に達した `limit` も集計します。
- `median ms` は各問題での時間の中央値を取り、さらに群内で中央値を取った値です。`pairs` はその方式と `auto` で最適解を得た共通問題数です。`time/auto` は共通問題ごとに計算した「比較方式の時間中央値 ÷ auto の時間中央値」の中央値です。2.0 倍なら auto の所要時間が半分、0.5 倍なら 2 倍という方向です。タイムアウトが多いと共通問題が偏るので、必ず件数と比率を併記します。
- 全解について変数集合・上下限・整数性・制約を許容誤差 1e-6 で検算し、目的値を再計算します。目的値の照合には絶対許容誤差 1e-6、相対許容誤差 1e-8 を使います。最適値どうしの不一致や最適値より良い実行可能解があれば `conflict` に理由を記録し、その問題を全方式の速度集計から外します。解の実行可能性の検算だけでは最適性を独立に証明できません。実行不可能・非有界の判定はソルバーに依存します。
- JSON には各入力の SHA-256、設定、実行順、バージョン、全試行と集計を残します。ローカル入力では元ファイルのハッシュ `file_sha256` とモデルのハッシュ `sha256` を区別します。結果にはファイル名やエラーの一部が含まれるため、共有前に内容を確認してください。
- 終了コードは正常な計測が 0、入力の読込エラー・求解エラー・検算失敗・判定矛盾が 1、引数や Gurobi 起動の問題が 2 です。時間制限への到達は計測結果として扱います。

検算や集計のテストは開発依存関係を導入後、`python -m pytest benchmarks` で実行できます。

### 配布した測定の再現

合成問題の元データは [synthetic.json](reports/synthetic.json) にあります。Linux x86-64、Python 3.12 とロックされた依存、C++ 拡張ありの環境を使用しました。入力モデルの構築時間や HTTP の起動時間は入っていません。共有環境のスケジューリングにより、短時間の差には揺れがあります。

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python benchmarks/run.py --instances 8 --repeats 4 --time-limit 2 --out benchmarks/results-replay.json
```

MIPLIB 2017 Benchmark Set v2 は [公式表](https://miplib.zib.de/set_benchmark.html) の Nonz. 昇順で先頭 5 問を開発用、続く 5 問を追加評価用としました。全 240 問の代表標本ではありません。[公式の配布物](https://miplib.zib.de/download) から対象の MPS、v38 の .solu、v1.0.4 の検算ツールを取得し、配布元の README に沿って GMP・zlib と C++ コンパイラで checker をビルドします。実行ファイルとデータは再配布していません。

```bash
python benchmarks/check_miplib.py --data private/mps --checker private/checker/solchecker \
  --solu private/miplib2017-v38.solu --out benchmarks/results-small.json
python benchmarks/check_miplib.py --data private/mps --checker private/checker/solchecker \
  --solu private/miplib2017-v38.solu --holdout --out benchmarks/results-holdout.json
```

対象ファイル名はスクリプト内の CASES と HOLDOUT に `.mps.gz` を付けたものです。ログには取得ファイルの SHA-256 と checker の判定が入っています。元の MPS と出力した一時 SOL を入力として、整数性・線形制約・目的値の許容差を 1e-6 に指定します。検算ツールは解の正しさを確認します。最適性と実行不可能性の独立証明は別途必要です。

比較対象のライセンスは実行者が保有する契約を確認してください。[gurobipy 14.0.0 の評価版契約](https://pypi.org/project/gurobipy/14.0.0/) の 2.2 節にベンチマーク結果の公表制限があります。評価版や契約上共有できない結果はリポジトリに入れない運用を想定しています。Gurobi 比較コードはこの版では未実行です。
