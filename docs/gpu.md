# GPU を使う

EiyaOpt は GPU がなくても動きます。GPU が効くのは、大きな LP と、項の多い二次の二値最適化です。小さな問題では、GPU にデータを送る前に CPU で終わります。

| 環境 | 使うもの | 対象 |
| --- | --- | --- |
| Linux と NVIDIA GPU | `pip install cuopt-cu12 --extra-index-url=https://pypi.nvidia.com`（CUDA 13 は `cuopt-cu13`） | 係数が 20 万個以上の LP、MILP の解の探索 |
| NVIDIA GPU | `pip install "eiyaopt[gpu]"`（PyTorch） | 1,000 変数以上の密な QUBO |
| Apple シリコンの Mac | 同上 | 計測と実験用。通常の計算では CPU だけを使う |

NVIDIA GPU を使う経路は、公式の仕様に沿って実装しましたが、この版ではまだ実機で確認していません。

```bash
eiyaopt gpu            # 見つかった GPU と速度を表示
EIYAOPT_GPU=off eiyaopt solve model.mps   # GPU を使わない
```

QUBO の GPU 探索は、並列準量子アニーリング（[Ichikawa and Arai, 2025](https://arxiv.org/abs/2409.02135)）です。多数の候補を同時に更新し、最後は CPU のタブー探索で仕上げます。M2 の Mac では CPU の探索が GPU と同等以上だったため、既定では使いません。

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

自分で notebook を使う場合は、[benchmarks/gpu.py](../benchmarks/gpu.py) で GPU の効果を測れます。
