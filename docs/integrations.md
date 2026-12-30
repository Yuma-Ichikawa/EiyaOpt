# ほかのアプリとつなぐ

| 使いたいアプリ | つなぎ方 |
| --- | --- |
| Excel、Numbers、Google スプレッドシート | 「書き出し」の Excel で表を保存し、編集してから EiyaOpt にドロップする。セルの範囲は、コピーして Studio の表にそのまま貼り付けられる。結果は「結果を表としてコピー」で戻す。 |
| メール、社内 Wiki | 「レポート (HTML)」を添付する。1 つのファイルで完結し、外部と通信しない。印刷すれば PDF になる。 |
| Claude、Cursor、VS Code、Codex など | [AI アシスタントから使う](ai.md) |
| Jupyter、pandas | `solve()` の結果はそのまま表として表示される。`result.to_frame()` でデータフレームになる。 |
| QQA（最大カット、QUBO、GPU） | `pip install "eiyaopt[qqa]"`。該当するモデルを自動で渡す（[分担](gpu.md)）。 |
| PuLP で書いたプログラム | `problem.solve(EiyaOptSolver())` |
| Gurobi、CPLEX、HiGHS、SCIP、CBC | LP と MPS を読み書きする。 |
| n8n、Zapier、Make、Power Automate | HTTP の `POST /api/solve` を呼ぶ。定義は `/openapi.json`。クラウドのサービスから呼ぶ場合は、[共有サーバー](operations.md)として公開する。 |
| ショートカット、Raycast、cron | `eiyaopt solve plan.xlsx --json` を実行する。 |
| Google Colab の GPU | [GPU を使う](gpu.md) |
| Slurm に慣れている人 | `eiyaopt sbatch`、`squeue`、`scancel`、`sacct`（[使い方](operations.md)） |

## Excel の形

「決めること」と「守ること」の 2 枚のシートがモデルです。列の意味は Studio の表と同じです。見出しは日本語と英語のどちらでも読み取ります。

| 決めること | 名前 | 種類 | 下限 | 上限 | 1 あたりの効果 |
| --- | --- | --- | ---: | ---: | ---: |
| | 椅子 | 整数 | 0 | | 45 |

| 守ること | 名前 | 関係 | 限度 | 椅子 | 机 |
| --- | --- | --- | ---: | ---: | ---: |
| | 木材 | ≤ | 300 | 2 | 5 |

「モデル」のシートで、目標を「最大」か「最小」にします。最初は、テンプレートを書き出したファイルを手本にすると簡単です。

## HTTP から呼ぶ

```bash
curl -s http://127.0.0.1:8000/api/convert -H 'Content-Type: application/json' \
  -d '{"content": "max: 45 a + 70 b\nwood: 2 a + 5 b <= 100\nint a, b"}' | jq '{model}' \
  | curl -s http://127.0.0.1:8000/api/solve -H 'Content-Type: application/json' -d @- | jq .values
```
