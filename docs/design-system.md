# EiyaOpt Studio デザイン仕様

Web、デスクトップアプリ、チャット内の結果表示に共通の仕様です。基準は Apple Human Interface Guidelines（HIG）です。使いやすさとアクセシビリティを最優先し、余白・グリッド・レスポンシブの規則は他の 5 つから、互いに矛盾しない部分だけを取り入れました。値の定義は [tokens.css](../src/eiyaopt/studio/assets/tokens.css) にだけ置き、[check_design.py](../scripts/check_design.py) が CI で逸脱を検出します。

## 何をどこから採用したか

| 項目 | 採用した規則 | 出典 |
| --- | --- | --- |
| 階層 | 重要な情報を上と先頭側に置く。1 画面の強調ボタンは 1 つにする | [HIG Layout](https://developer.apple.com/design/human-interface-guidelines/layout)、[Buttons](https://developer.apple.com/design/human-interface-guidelines/buttons) |
| 文字 | システム書体。見出しは太さと大きさで区別し、書体は増やさない | [HIG Typography](https://developer.apple.com/design/human-interface-guidelines/typography) |
| コントラスト | 本文 4.5:1、部品と図形 3:1 以上。明暗の両方で満たす | [HIG Accessibility](https://developer.apple.com/design/human-interface-guidelines/accessibility) |
| 操作領域 | マウスでは 32 px（macOS の既定 28 pt 以上）、タッチでは 44 px | HIG Accessibility |
| 余白 | 4 px を単位とする 1 本の尺度 | [Fluent 2](https://fluent2.microsoft.design/layout)、[Carbon](https://carbondesignsystem.com/elements/spacing/overview/)、[Atlassian](https://atlassian.design/foundations/spacing) |
| グリッド | 12 列。Ant Design の 24 列は、この密度では半分の 12 列で足りる | [Ant Design](https://ant.design/components/grid)、Fluent 2 |
| 画面幅 | 600、840、1200 px で切り替える | [Material 3 window size classes](https://developer.android.com/develop/ui/compose/layouts/adaptive/use-window-size-classes) |

## 余白は 1 本の尺度だけを使う

| トークン | px | 用途 |
| --- | ---: | --- |
| `--space-1` | 4 | 部品の内側、ラベルと入力欄 |
| `--space-2` | 8 | アイコンと文字、関連する要素の間 |
| `--space-3` | 12 | ボタンの左右、お知らせの内側 |
| `--space-4` | 16 | カードの内側、カード内の要素の間 |
| `--space-5` | 24 | 大きな画面のグリッド間隔と外側の余白 |
| `--space-6` | 32 | 節と節の間 |
| `--space-7` | 48 | 空の状態の上下 |
| `--space-8` | 64 | 最大の区切り |

Fluent の 6、10、20、Atlassian の 6、20、40、80 は使いません。段階を増やすと、隣り合う画面で似て非なる余白が混ざるためです。

## 文字

HIG の文字スタイルを基に、日本語が詰まらないよう行の高さを 4 px 単位に広げました。

| トークン | 大きさ / 行 | 用途 |
| --- | --- | --- |
| `--text-caption` | 12 / 16 | 表の見出し、補助情報 |
| `--text-footnote` | 13 / 20 | ボタン、表、説明 |
| `--text-body` | 15 / 24 | 本文 |
| `--text-headline` | 17 / 24 太字 | カード内の見出し |
| `--text-title2` | 22 / 28 太字 | カードの題 |
| `--text-title1` | 28 / 36 太字 | ページの題 |
| `--text-hero` | 48 / 56 太字 | 結果の値。1 画面に 1 つ |

## 色

役割で名付けたトークンを使います。強調色は EiyaOpt の藍色で、押せるものと選択中のものだけに使います。良好、注意、問題の 3 色には必ずアイコンか文字を添えます。グラフの 2 色は色覚の多様性を検証済みの組み合わせで、部品の色とは分けています。

## レイアウト

| 幅 | 移動 | モデルと結果 |
| --- | --- | --- |
| 600 px 未満 | 下部のタブバー | 縦に並べ、「計算する」の後に結果へ移動 |
| 600〜839 px | 下部のタブバー | 縦に並べる |
| 840〜1199 px | サイドバー（隠せる） | 縦に並べる |
| 1200 px 以上 | サイドバー（隠せる） | 7 列と 5 列。結果はスクロール中も見える |

## 部品の規則

- **ボタン** 動詞で始めます。強調は 1 画面に 1 つです。消去は強調せず、直後に取り消せるようにします。
- **表** 名前の列を固定します。条件の表は「名前、関係、限度」を先に置き、変数が増えても限度が隠れないようにします。数字は右にそろえ、等幅数字を使います。
- **入力** `1,000` と全角数字を受け付けます。誤りはその欄に示し、入力した文字は消しません。
- **進行** 0.5 秒以内に終わる計算では何も点滅させません。長い計算では値の推移を描き、いつでも「ここで止める」を選べます。
- **空の状態** 次にする操作を 1 つ示します。
- **図** 軸は 1 本です。2 系列以上には凡例を付け、同じ数字を表でも読めるようにします。

## アクセシビリティ

キーボードだけですべて操作でき、⌘K / Ctrl+K で全コマンドを検索できます。「視差効果を減らす」「コントラストを上げる」「強制カラー」の設定に従います。計算結果は読み上げの対象です。

## 点検

```bash
python scripts/check_design.py   # 余白、色、文字、画面幅、コントラスト、翻訳の抜け
python scripts/studio_smoke.py   # 実ブラウザでの操作、はみ出し、4 種類の画面幅
```
