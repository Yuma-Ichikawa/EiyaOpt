# Studio と API の運用

## 2 つの使い方

| | 個人のコンピュータ | 共有サーバー |
| --- | --- | --- |
| 起動 | デスクトップアプリ、または `eiyaopt serve` | `EIYAOPT_TOKEN` を設定して起動 |
| 接続元 | この端末だけ | トークンを持つ人 |
| 1 回の計算 | 最長 24 時間 | 60 秒 |
| 入力 | 64 MiB まで | 1 MiB、変数と制約が各 5,000、係数 50,000 まで |
| 混雑時 | 順番を待つ | 429 を返す |
| 予約した計算 | 使える | 使えない |

共有サーバーは単一組織での利用を想定します。利用者ごとの隔離と権限、課金はありません。

## 直接起動

```bash
python -m pip install ".[studio]"
eiyaopt serve --open
```

トークンがなければ、この端末からの、`localhost` か `127.0.0.1` あての要求だけに答えます。トークンがあれば、Studio は最初の計算時に入力を求め、タブを閉じるまで保持します。

## Docker Compose

Linux、Docker Engine、Compose v2 を想定しています。リポジトリ直下で実行します。初回はランダムな値を発行し、本番相当の環境では秘密情報ストアから環境変数に注入します。トークンは 32 文字以上の空白を含まない印字可能な ASCII です。

```bash
export EIYAOPT_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up --build --wait
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS -H "Authorization: Bearer $EIYAOPT_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "$(python -c 'import json; print(json.dumps(dict(model=json.load(open("examples/cargo.json")))))')" \
  http://127.0.0.1:8000/api/solve
docker compose down
```

期待する結果は `status=optimal`、`objective=22`、`details.verified=true` です。Compose の公開先はホストのループバックのみです。共有は TLS と認証を備えたゲートウェイ経由とし、直接のポート公開を避けてください。ゲートウェイで利用者別の割当とレート制限、本文上限、接続タイムアウト、監査と秘密値の除外を設定します。匿名アクセス可能なリバースプロキシを無認証モードの前に置かないでください。

## エンドポイントと制限

| 経路 | 契約 |
| --- | --- |
| GET /healthz | プロセスの生存、版、認証の要否を返す。実際に解けるかは上の小問題で確認する。 |
| GET /api/schema、/llms.txt | 入力の JSON Schema と、AI 向けの説明。 |
| GET /openapi.json | API 定義。 |
| POST /api/solve | application/json。認証設定時は Authorization ヘッダーに Bearer とトークンを渡す。 |
| POST /api/solve/stream | 同じ入力を受け取り、途中経過と結果を Server-Sent Events で返す。 |
| POST /api/stop/{id} | 実行中の計算を止め、その時点の最良の解を結果として返させる。 |
| POST /api/convert、/api/export | 形式の変換。 |
| POST /api/relax、/api/sweep | 限度を緩める案と、数字を 1 つ動かしたときの変化。 |
| /mcp | MCP（Streamable HTTP）。認証は API と同じ。 |
| GET / | Studio。外部のファイルは読み込まない。 |

HTTP ではファイルのパスを受け取りません。計算は別プロセスで行い、異常終了しても Studio は動き続けます。求解プロセスは再利用し、同時に使うのは 2 つまでです。制限時間を 30 秒超えたプロセスは打ち切ります。Compose はコンテナ全体に CPU 2、メモリ 2 GiB、プロセス数 128 を割り当てます。

| 症状 | 確認箇所 |
| --- | --- |
| 401 / 403 | トークンと接続元。トークン変更時はプロセスを再作成する。 |
| 408 / 413 / 415 | 受信時間、モデル規模、Content-Type。大きい入力は CLI から実行する。 |
| 422 | detail の入力箇所、時間上限、エンジン適用条件。 |
| 429 | 同時求解枠が使用中。Retry-After と再試行回数の上限を設ける。 |
| 500 / 504 | 子プロセスの異常終了か監視時間の超過。メモリと CPU の上限を確認する。 |
| HTTP 200 で error | 求解や検算に失敗。解として使わず、再現する最小モデルを作る。 |

サーバーはリクエスト本文を記録するストレージを持ちません。外部ログ基盤、プロキシ、ブラウザのデータ保持には別の設定が必要です。運用監視には応答時間の p50 / p95 / p99、429・504・検算失敗の件数、実行可能解を得た率、メモリ上限での強制終了数を使います。モデル名や変数名をラベルに含めないようにします。

## 計算を予約する

長い計算は Slurm と同じ書き方で予約できます。1 台の中で動く簡易版で、Slurm 本体は不要です。

```bash
eiyaopt sbatch -J plan -t 2:00:00 -c 8 model.mps
eiyaopt sbatch --array=0-9%2 sweep.sh      # #SBATCH 行と SLURM_ARRAY_TASK_ID に対応
eiyaopt sbatch -d afterok:12 --wrap "python report.py"
eiyaopt squeue
eiyaopt scancel 13
eiyaopt sacct
```

到着順に、コア数の範囲で実行します。モデルとスクリプトは予約した時点の内容を使います。記録は macOS では `~/Library/Application Support/EiyaOpt`、Windows では `%LOCALAPPDATA%\EiyaOpt`、Linux では `~/.local/state/eiyaopt` に置き、`EIYAOPT_HOME` で変更できます。スケジューラは予約があるときだけ動きます。

## デスクトップアプリを配布する

`python -m pip install ".[desktop,package]"` の後に `python packaging/build.py` を実行すると、その OS 用のアプリを作り、実際に窓を開いて小さな問題を解く自己診断まで行います。CI は macOS（Apple シリコンと Intel）と Windows の両方で同じ手順を実行します。

配布物には署名がありません。初回起動時に macOS は「開発元を確認できない」、Windows は SmartScreen の警告を表示します。社外に配る前に、Apple Developer ID での署名と公証、Windows のコード署名証明書を用意してください。`v0.2.0` のようなタグを push すると、[release.yml](../.github/workflows/release.yml) が全 OS 分を作り、ハッシュ値とともにリリースを公開します。

## パッケージ、更新、切り戻し

- Python 3.12 のコンテナ用依存関係は `deploy/requirements.lock` にハッシュ付きで固定しています。更新は `uv pip compile pyproject.toml --extra studio --python-version 3.12 --generate-hashes --output-file deploy/requirements.lock` で行い、変更とハッシュをレビューします。OS とビルド用パッケージは未固定です。外部配布の候補は基底イメージを digest で固定し、依存の脆弱性・ライセンスと成果物の署名を確認します。
- CI は Linux の Python 3.11～3.13、macOS、Windows でテストします。Linux では静的検査、デザイン規則の検査、ブラウザ操作とアクセシビリティの検査、認証付き Compose の動作も確認します。
- ブラウザ試験は `python -m pip install playwright`、`python -m playwright install chromium` の後、無認証の Studio を起動して `python scripts/studio_smoke.py` を実行します。`AXE_PATH` に axe-core の `axe.min.js` を指定すると、アクセシビリティも調べます。
- 公開の前に対象 OS での Compose 起動、認証拒否、異常終了からの復旧、2 件並列時の負荷、トークン更新、配布権限、依存とコンテナの監査を確認します。組織ごとの認証・隔離までは共用の公開 API にしません。
- 旧版のイメージと設定を保持し、不正解、エラー率上昇、メモリ逼迫時には新規流入を止めます。進行中の計算が終了してから旧版の digest へ戻し、healthz と小問題を確認します。暫定解は永続化されないため、打ち切った計算は再投入します。
