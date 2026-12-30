# Studio と API の運用

## 運用範囲

現状はローカル利用または単一組織内の試験提供を想定します。外部向けの公開、課金、組織別の隔離、アクセス権限の委譲、永続ジョブキューは実装していません。このリポジトリで提供するのはアプリ、コンテナ定義、チェック手順です。公開サービスや外部レジストリは作成していません。

## 直接起動

```bash
python -m pip install ".[studio]"
eiyaopt serve --host 127.0.0.1 --port 8000
```

[Studio](http://127.0.0.1:8000/) の最初のサンプルで検証します。トークン未設定時の求解はループバックの接続元と Host に限ります。共有ホストではトークンを設定します。認証が有効な場合は Studio の「設定」にトークンを貼り、適用して実行します。クライアントはトークンをメモリにのみ保持します。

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
| GET /api/schema | JSON Schema による入力契約。 |
| GET /openapi.json | API 定義。 |
| POST /api/solve | application/json。認証設定時は Authorization ヘッダーに Bearer とトークンを渡す。 |
| GET / | Studio。JS と CSS は同じホストから取得する。 |

HTTP の既定は 30 秒、Studio の初期値は 10 秒です。1 回の計算は最大 60 秒、入力 1 MiB、変数と制約は各 5,000 個、行の係数エントリ数の合計は 50,000 個までです。HTTP ではパスを受け取らず、検証済みの JSON を子プロセスへ渡します。専用の子プロセスは 1 問で終了します。求解枠は ASGI プロセスごとに 2 件で、設定時間を 5 秒超過した子プロセスは打ち切ります。Compose は CPU 2、メモリ 1 GiB、プロセス数 96 をコンテナ全体に割り当てます。リクエスト単位のメモリ保証はありません。

| 症状 | 確認箇所 |
| --- | --- |
| 401 / 403 | トークンと接続元。トークン変更時はプロセスを再作成する。 |
| 408 / 413 / 415 | 受信時間、モデル規模、Content-Type。大きい入力は CLI から実行する。 |
| 422 | detail の入力箇所、時間上限、エンジン適用条件。 |
| 429 | 同時求解枠が使用中。Retry-After と再試行回数の上限を設ける。 |
| 500 / 504 | 子プロセスの異常終了か監視時間の超過。メモリと CPU の上限を確認する。 |
| HTTP 200 で error | 求解や検算に失敗。解として使わず、再現する最小モデルを作る。 |

サーバーはリクエスト本文を記録するストレージを持ちません。外部ログ基盤、プロキシ、ブラウザのデータ保持には別の設定が必要です。運用監視には応答時間の p50 / p95 / p99、429・504・検算失敗の件数、実行可能解を得た率、メモリ上限での強制終了数を使います。モデル名や変数名をラベルに含めないようにします。

## パッケージ、更新、切り戻し

- Python 3.12 のコンテナ用依存関係は `deploy/requirements.lock` にハッシュ付きで固定しています。更新は `uv pip compile pyproject.toml --extra studio --python-version 3.12 --generate-hashes --output-file deploy/requirements.lock` で行い、変更とハッシュをレビューします。OS とビルド用パッケージは未固定です。外部配布の候補は基底イメージを digest で固定し、依存の脆弱性・ライセンスと成果物の署名を確認します。
- CI では Linux の Python 3.11～3.13 を対象に、静的検査、テスト、ネイティブ拡張、配布物ビルド、短い計測、認証付き Compose の動作を検証するジョブを定義しています。PuLP 4.4 を利用するテストは Python 3.12 以上で実行します。
- ブラウザ試験は開発環境で `python -m pip install playwright` と `python -m playwright install chromium` を実行し、無認証のローカルサーバーを起動して別端末から `python scripts/studio_smoke.py` を実行します。`STUDIO_URL` で参照先を変更できます。
- 公開の前に対象 OS での Compose 起動、認証拒否、異常終了からの復旧、2 件並列時の負荷、トークン更新、配布権限、依存とコンテナの監査を確認します。組織ごとの認証・隔離までは共用の公開 API にしません。
- 旧版のイメージと設定を保持し、不正解、エラー率上昇、メモリ逼迫時には新規流入を止めます。進行中の計算が終了してから旧版の digest へ戻し、healthz と小問題を確認します。暫定解は永続化されないため、打ち切った計算は再投入します。
