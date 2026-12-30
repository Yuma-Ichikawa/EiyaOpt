# AI アシスタントから使う

EiyaOpt は [Model Context Protocol](https://modelcontextprotocol.io)（MCP）サーバーとして動きます。登録すると、会話の中で「材料 100、作業 90 時間で何個ずつ作るべき？」のように頼めます。計算は手元のコンピュータで行い、EiyaOpt が外部に通信することはありません。会話の内容は、お使いの AI の規約に従って扱われます。

## 登録する

デスクトップアプリか `eiyaopt serve` の「AI 連携」に、そのままコピーできる設定が表示されます。手で書く場合は次のとおりです。アプリ版では `eiyaopt` の代わりに、macOS は `/Applications/EiyaOpt.app/Contents/MacOS/eiyaopt-cli`、Windows は `%LOCALAPPDATA%\Programs\EiyaOpt\eiyaopt-cli.exe` を指定します。

| クライアント | 方法 |
| --- | --- |
| Claude（デスクトップ） | [リリース](https://github.com/Yuma-Ichikawa/EiyaOpt/releases)の `.mcpb` を開く。または `claude_desktop_config.json` に下の JSON を追加 |
| Claude Code | `claude mcp add --scope user eiyaopt -- eiyaopt mcp`。スキル付きのプラグインは `/plugin marketplace add Yuma-Ichikawa/EiyaOpt` |
| Cursor、Gemini CLI | `~/.cursor/mcp.json`、`~/.gemini/settings.json` に下の JSON を追加 |
| VS Code | `code --add-mcp '{"name":"eiyaopt","command":"eiyaopt","args":["mcp"]}'` |
| Codex | `~/.codex/config.toml` に `[mcp_servers.eiyaopt]`、`command = "eiyaopt"`、`args = ["mcp"]` |
| ChatGPT | HTTPS で公開したサーバーの `/mcp` をコネクタに登録（[運用手順](operations.md)） |

```json
{ "mcpServers": { "eiyaopt": { "command": "eiyaopt", "args": ["mcp"] } } }
```

Studio の起動中は `http://127.0.0.1:8000/mcp` でも接続できます（Streamable HTTP）。

## ツール

| 名前 | 役割 |
| --- | --- |
| `solve_optimization` | 解いて、答え・余裕のない条件・説明を返す。進み具合も通知する |
| `check_model` | 解かずに読み取り、規模と整えたモデル、Studio で開くリンクを返す |
| `suggest_relaxation` | 解がないとき、どの限度をどれだけ緩めればよいかを返す |
| `compare_scenarios` | 数字を変えた複数の案をまとめて解く |
| `suggest_alternatives` | 値がほぼ同じで、内容の違う案を返す |
| `convert_model` | 数式テキスト、JSON、LP、MPS、Python を相互に変換 |
| `list_examples` | 用途別の小さなモデル |
| `submit_job`、`job_status`、`cancel_job` | 数分以上かかる計算を予約する。共有サーバーでは無効 |

[MCP Apps](https://github.com/modelcontextprotocol/ext-apps) に対応したクライアントでは、結果が会話の中に画面として表示されます。モデルに誤りがあると行番号と理由を返すので、AI が自分で直せます。

## MCP を使わない場合

- **どの AI でも** Studio の「AI で作る」で依頼文をコピーし、返事を貼り付けます。
- **HTTP** `POST /api/convert` で文章形式を JSON に、`POST /api/solve` で求解します。定義は `/openapi.json`、AI 向けの説明は `/llms.txt` にあります。
- **関数呼び出し** `eiyaopt schema` が、各社の API に渡せる JSON Schema を出力します。
