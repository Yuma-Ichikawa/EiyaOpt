# GPU を使う

EiyaOpt は GPU がなくても動きます。GPU が効くのは、大きな LP と、項の多い二次の二値最適化（QUBO）です。小さな問題では、GPU にデータを送る前に CPU で終わります。GPU の計算は、それぞれ専用のパッケージに任せます。

| 対象 | パッケージ | 環境 |
| --- | --- | --- |
| 最大カットなどの QUBO | [QQA](https://github.com/Yuma-Ichikawa/QQA4CO)（`pip install "eiyaopt[qqa]"`） | CPU、NVIDIA GPU、Apple シリコン |
| 係数が 20 万個以上の LP、MILP の解の探索 | [NVIDIA cuOpt](https://github.com/NVIDIA/cuopt)（`pip install cuopt-cu12 --extra-index-url=https://pypi.nvidia.com`。CUDA 13 は `cuopt-cu13`） | Linux と NVIDIA GPU |

cuOpt を使う経路は、公式の仕様に沿って実装しましたが、この版ではまだ NVIDIA GPU の実機で確認していません。

```bash
eiyaopt gpu            # 見つかった GPU とパッケージを表示
EIYAOPT_GPU=off eiyaopt solve model.mps
```

## QQA との分担

QQA は、並列準量子アニーリング（[Ichikawa and Arai, ICLR 2025](https://openreview.net/forum?id=9EfBeXaXf0)）を中心とする、組合せ最適化の探索ライブラリです。EiyaOpt は、制約のない二値の二次計画を見つけると QQA に渡し、戻った解を検算します。300 変数以下なら、その解を出発点にして最適性の証明を続けます。QQA がない環境では、積を線形に直して解きます。小さな問題は同じように最適解を証明できますが、大きな問題では解の質が下がります。

## Google Colab の GPU で計算する

Google 公式の [Colab CLI](https://github.com/googlecolab/google-colab-cli) を使い、手元のモデルを Colab で解いて結果だけを受け取ります。

```bash
uv tool install google-colab-cli
colab sessions                                             # 初回だけ。Google にサインイン

eiyaopt solve model.mps --on colab --gpu T4 --time-limit 300
eiyaopt sbatch --gres=gpu:A100:1 -t 30 model.mps           # 予約して後で確認
eiyaopt squeue
```

計算が終わると、借りた計算機は自動で解放されます。モデルはご自身の Colab に送られるので、社外に出せないデータには使わないでください。戻った解は手元で検算します。使える GPU と消費する Compute Unit は、Colab の契約によって変わります。

[benchmarks/gpu.py](../benchmarks/gpu.py) で GPU の効果を測れます。
