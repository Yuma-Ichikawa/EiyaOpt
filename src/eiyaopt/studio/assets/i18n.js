import { MESSAGES_JA } from "./messages.js";

const JA = {
  home: "ホーム", model: "モデル", compare: "比較", connect: "AI 連携", settings: "設定",
  recent: "最近のモデル", skip: "本文へ移動", toggleSidebar: "サイドバーの表示を切り替え",
  heroTitle: "何を決めますか？", heroText: "資料を渡すと、最良の計画と、その証明が出ます。",
  leapFrom: "いまの案", leapTo: "証明された最良", proven: "これより良い答えはないと証明済み", certain: "理論上の限界まで、あと最大 {0}%",
  aboutTitle: "「えいや」について", aboutText: "「えいや！」は、迷いを断ち切る掛け声です。EiyaOpt は、その思い切りに証明を添えます。朱い印は、これより良い答えがないという証明です。",
  startGuide: "質問に答えて作る", startGuideText: "はじめての方に",
  back: "戻る", next: "次へ", guideStep: "{0} / 3", guideGoal: "どうしたいですか？", guideMax: "利益や効果を増やす", guideMin: "費用や手間を減らす",
  guideItems: "何について決めますか？", guideItemsMax: "1 行に 1 つ、名前と 1 つあたりの利益を書きます。", guideItemsMin: "1 行に 1 つ、名前と 1 つあたりの費用を書きます。", guideItemsExample: "椅子 45\n机 70",
  guideKind: "数え方", guideLimits: "限りがあるものは何ですか？", guideNeeds: "最低限必要なものは何ですか？", guideLimitsText: "1 行に 1 つ、名前と量を書きます。", guideLimitsExample: "木材 100\n作業時間 90",
  guideUse: "それぞれ 1 つにつき、どれだけ使いますか？", guideLine: "「{0}」に数が見つかりません。「椅子 45」のように書いてください。", guideEmpty: "1 つ以上書いてください。",
  startAI: "AI で作る", startAIText: "文章で伝える",
  startFile: "モデルを開く", startFileText: ".eiya、.xlsx、.lp、.mps、.json",
  startBlank: "白紙から作る", startBlankText: "空の表から",
  templates: "よくある決めごと", untitled: "新しいモデル",
  table: "表", formula: "数式", json: "JSON", viewAs: "モデルの表示方法",
  goal: "目標", maximize: "最大にする", minimize: "最小にする", direction: "目標の向き",
  decisions: "決めること", decisionsHint: "計算で決める量や選択",
  limits: "守ること", limitsHint: "予算、時間、在庫など",
  addVariable: "決めることを追加", addConstraint: "条件を追加",
  name: "名前", kind: "種類", lower: "下限", upper: "上限", effect: "1 あたりの効果", relation: "関係", limit: "限度", per: "{0} 1 あたり", actions: "操作",
  continuous: "小数も可", integer: "整数", binary: "する / しない",
  none: "なし", remove: "{0} を削除", coefficient: "{0} の {1} の係数", fieldOf: "{0} の{1}",
  quadraticNote: "目標に 2 乗や積の項があります。編集は「数式」で行えます。", editFormula: "数式で編集",
  largeModel: "{0} 個の変数と {1} 個の条件があります。大きいため、表では表示していません。",
  formulaHint: "1 行に 1 つずつ書きます。例: 「木材: 2 椅子 + 5 机 <= 100」。整数は「int 椅子」、する / しないは「bin 椅子」。",
  sourceLabel: "モデルのソース", applied: "反映しました",
  solve: "計算する", solving: "計算中", stop: "ここで止める", stopHint: "今までで最も良い答えを使います",
  result: "結果", noResult: "まだ計算していません", noResultText: "「計算する」を押してください。",
  stale: "モデルが変わりました。計算し直すと更新されます。",
  optimal: "最適", feasible: "実行可能", infeasible: "条件が矛盾", unbounded: "上限なし",
  infeasible_or_unbounded: "解なし", limitStatus: "時間切れ", error: "エラー",
  answer: "答え", conditions: "条件", graph: "図", details: "詳細", resultView: "結果の表示",
  value: "値", contribution: "目標への寄与", used: "使用量", room: "余裕", usage: "使用率", tight: "余裕なし", showZero: "0 の項目も表示",
  andMore: "ほか {0} 件は書き出しで確認できます。",
  suggest: "緩める案を調べる", suggestTitle: "この変更で解けるようになります", applyAll: "すべて適用", noSuggestion: "条件を緩めても解けません。上限と下限の組み合わせを確認してください。",
  changeFromTo: "{0}: {1} → {2}", suggestNote: "合計の変更が最も小さい案です。",
  progress: "計算の進み方", bestSoFar: "見つかった値", bound: "理論上の限界", seconds: "秒", region: "条件を満たす範囲", bestPoint: "最適な点",
  sceneTree: "分枝切除", sceneTreeText: "高さは、その枝で届きうる最良の値です。上の面に触れた枝は切り落とします。",
  scenePopulation: "準量子アニーリング（QQA）", scenePopulationText: "点は変数です。中央の円盤が「未定」で、上の 1 と下の 0 に分かれます。",
  sceneRace: "解法の競争", sceneRaceText: "ふたつの面が重なると、証明が完了します。",
  sceneHelp: "ドラッグか矢印キーで回せます。", openBranch: "調べている枝", cutOff: "切り落とした枝", openBranches: "残りの枝", cuts: "切除平面", undecided: "未定", replicas: "レプリカのエネルギー", variables: "変数",
  replay: "もう一度見る", expand: "画面全体で見る", asChart: "グラフで見る", as3d: "3D で見る",
  dataTable: "数値を表で見る", noGraph: "この結果に図はありません。",
  engine: "解法", elapsed: "計算時間", gap: "改善余地", verified: "検算", passed: "合格", nodes: "探索ノード", members: "並行した解法",
  whatIf: "もし限度を変えたら", whatIfText: "動かすと計算し直します。モデルは変わりません。", useThis: "この限度にする", reset: "戻す", change: "{0}（{1}）", same: "変化なし",
  others: "別の案を探す", separator: "、", othersTitle: "値がほぼ同じ、別の案", othersText: "最良の値から 5% 以内で、内容ができるだけ違う案です。", noOthers: "5% 以内に、内容の違う案はありません。", plan: "案 {0}", moreChanges: "ほか {0} 件",
  gpu: "GPU", gpuNone: "見つかりません。計算は CPU で行います", gpuReady: "{0} を利用できます", saveScenario: "比較に追加", scenarioSaved: "「{0}」を比較に追加しました", view: "見る",
  compareTitle: "条件を変えて比べる", compareText: "結果を並べる。数字をひとつ動かして影響を見る。",
  saved: "保存した結果", noScenarios: "保存した結果はまだありません", noScenariosText: "モデルの結果で「比較に追加」を押すと、ここに並びます。",
  restore: "このモデルを開く", delete: "削除", sweep: "数字を動かしてみる", sweepWhat: "動かす数字", from: "から", to: "まで", run: "調べる",
  sweepResult: "{0}を動かしたときの目標の値", sweepGap: "線のない範囲では、条件をすべて満たす答えがありません。", limitOf: "条件「{0}」の限度", effectOf: "「{0}」の効果",
  noSweep: "先にモデルを作り、条件を 1 つ以上加えてください。", noPlan: "解なし",
  connectTitle: "AI から EiyaOpt を使う", connectText: "MCP に対応した AI から使えます。計算はこのコンピュータで行います。",
  client: "接続する AI", copy: "コピー", copied: "コピーしました", openApp: "{0} で追加",
  tryAsking: "登録したら、こう聞いてみてください", example: "「椅子は利益 45、机は 70。木材 100、作業 90 時間で、椅子は木材 2 と 3 時間、机は 5 と 2 時間使う。何個ずつ作るのが最適？ EiyaOpt で計算して」",
  noMcp: "このサーバーでは MCP が無効です。pip install \"eiyaopt[studio]\" で有効になります。",
  httpNote: "Studio の起動中だけ使えます。", chatgptNote: "ChatGPT から直接接続できるのは、HTTPS で公開した MCP サーバーです。EIYAOPT_TOKEN を設定したサーバーを用意し、開発者モードのコネクタに次の URL を登録してください。",
  aiTitle: "AI で作る", aiStep1: "決めたいことを書く", aiPlaceholder: "例: 3 つの店舗に 2 つの倉庫から商品を送ります。運賃は…",
  aiStep2: "依頼文をコピーして、お使いの AI に貼り付ける", aiCopy: "依頼文をコピー", aiStep3: "AI の返事を貼り付ける", aiPaste: "返事をそのまま貼り付けてください", aiImport: "モデルを作る", aiPrivacy: "EiyaOpt がこの文章を外部に送ることはありません。",
  appearance: "外観", system: "自動", light: "ライト", dark: "ダーク", language: "言語", autoSolve: "変更したら自動で計算", autoSolveText: "小さなモデルで有効です",
  timeLimit: "計算時間の上限（秒）", threads: "使うコア数", threadsText: "0 は自動です。1 にすると毎回同じ手順で計算します", method: "解法", methodAuto: "自動（おすすめ）", methodPortfolio: "複数の解法を並行", clearData: "保存データを消去", clearDataText: "最近のモデルと比較の結果をこのブラウザから消します", clear: "消去", cleared: "消去しました", undo: "取り消す",
  shortcuts: "キーボードショートカット", commands: "コマンドを検索", redo: "やり直す", exportAs: "書き出し", exportMenu: "書き出しと共有",
  exportText: "数式テキスト (.eiya)", exportJson: "モデル JSON", exportExcel: "Excel (.xlsx)", exportReport: "レポート (HTML)", copyTable: "結果を表としてコピー", exportLp: "LP 形式", exportMps: "MPS 形式", exportPython: "Python コード", exportCsv: "結果の CSV", exportResult: "結果の JSON", copyLink: "モデルを含むリンクをコピー", print: "結果を印刷",
  noResults: "見つかりません", close: "閉じる", cancel: "キャンセル", newModel: "新しいモデル", help: "使い方", dropHere: "ここにドロップして開く", more: "その他",
  fileTooLarge: "ファイルが大きすぎます", offline: "EiyaOpt に接続できません。アプリを開き直してください。", tokenTitle: "アクセストークン", tokenText: "このサーバーに設定された EIYAOPT_TOKEN を入力してください。", signIn: "接続",
  badNumber: "数値を入力してください", needName: "名前を入力してください", duplicate: "「{0}」は既に使われています", badBounds: "下限が上限を超えています", binaryBounds: "「する / しない」の上下限は 0 か 1 です", modelName: "モデルの名前", pasted: "表を貼り付けました", linkTooLong: "モデルが大きいため、リンクにできません。ファイルで書き出してください。", stopped: "ここまでの最良の答えです",
  plan: "プラン", planPlaceholder: "決めたいことを、ふだんの言葉で。表や資料はここにドロップ。", planStart: "最良の計画を出す", addFiles: "ファイルを追加", tryExample: "試す:", unknownFile: "この種類のファイルには対応していません",
  startOther: "ほかの始め方", planRunning: "計画を作っています", stopPlan: "やめる", again: "もう一度",
  step_read: "資料を読む", step_understand: "依頼を理解する", step_model: "定式化する", step_solve: "最良の計画を求める", step_review: "確かめて説明する",
  tableOf: "{0}・{1} 行", loadingAI: "{0} を起動しています", writing: "{0} 文字を書きました", correcting: "モデルを直しています（{0}）", sizeOf: "決めること {0}、条件 {1}",
  askTitle: "あと少し教えてください", goOn: "続ける", youDecide: "おまかせで進める",
  openModel: "モデルを開く", newPlan: "新しい計画", thanToday: "今の計画", thanByHand: "手作業で順に決めた計画",
  moreThan: "{1}より {0} 多くなります。", lessThan: "{1}より {0} 少なくなります。", keepsRules: "今の計画は条件を破っています。これは、すべての条件を守る中で最良の計画です。", alreadyBest: "今の計画がすでに最良です。証明できました。", sameAsByHand: "手作業で順に決めた計画と同じ値です。最良だと証明できました。",
  todayPlan: "今", byHandPlan: "手作業", bestPlan: "最良", todayBreaks: "今の計画は次の条件を満たしていません: {0}", notProven: "証明の前に時間切れになりました。改善の余地は最大 {0}% です。",
  nothingChosen: "最良の計画では使いません。", notChosen: "選ばなかったもの {0} 件", yes: "する",
  timeSaved: "減らせる時間", tookSeconds: "この計画は {0} 秒でできました。", minutesByHand: "手作業での分数", howOften: "頻度", daily: "毎営業日", weekly: "毎週", monthly: "毎月", yearly: "毎年", savesHours: "1 年で {0} 時間減らせます。", enterMinutes: "手作業でかかる時間を入れてください。",
  usageTitle: "限度の使い方", howRead: "読み取った内容", doubtIdle: "この計画では「{0}」が一度も使われていません。条件が抜けていないか確かめてください。", doubtToday: "最良の計画が今の計画と同じです。今の計画が条件として扱われていないか確かめてください。", secondDraft: "{0} 本目の定式化で、結果を照らし合わせています", draftsAgree: "独立に書いた 2 本のモデルが同じ結果になりました。", draftsDiffer: "独立に書いたモデルの結果が一致しませんでした。下の条件を確かめるか、より高性能な AI を選んでください。", missed: "計画に反映していない文: {0}", unused: "計算に使っていない列: {0}", unfounded: "資料に見当たらない数字: {0}", assumed: "仮定したこと", pleaseCheck: "確認してください", rulesUsed: "条件と定式化（{0}）",
  changeTitle: "変更する", changePlaceholder: "青木さんは月曜に入れない", changeWord: "変更", change2: "作り直す", newData: "新しいデータで", newDataText: "同じ条件を新しいファイルに使います。AI は不要です。", repeatTitle: "新しいデータで繰り返す",
  impossibleTitle: "条件が矛盾しています",
  aiSetup: "使う AI", aiSetupText: "資料を読み、モデルを書きます", choose: "選ぶ", showHow: "方法を見る", aiChoose: "AI を選ぶ", aiHere: "{0}・外に出ません", aiThere: "{0}・クラウド",
  aiUse: "使う", aiModel: "モデル", aiLocal: "このコンピュータ", aiLocalText: "無料で、資料は外に出ません。", aiLocalNone: "このコンピュータでは使えません。", aiDownload: "{0}（{1} をダウンロード）", downloading: "ダウンロード中",
  aiClaudeText: "最も高性能です。資料は Anthropic に送られます。", aiKey: "API キー", aiKeyKept: "保存済み", aiKeyOptional: "キー（必要な場合）",
  aiServer: "ほかのサーバー", aiServerText: "OpenAI 形式のチャットに対応したサーバーを使えます。", aiFound: "起動中: {0}", aiManaged: "このサーバーでは {0} を使います。", aiNone: "このサーバーの管理者は AI を設定していません。", aiPasteInstead: "代わりにチャットアプリへ貼り付ける",
};
const EN = {
  home: "Home", model: "Model", compare: "Compare", connect: "Connect AI", settings: "Settings",
  recent: "Recent models", skip: "Skip to content", toggleSidebar: "Toggle sidebar",
  heroTitle: "What do you need to decide?", heroText: "Hand over your spreadsheets. Get the best plan, and the proof.",
  leapFrom: "Today’s plan", leapTo: "Proven best", proven: "Proven: no better plan exists", certain: "At most {0}% from the theoretical limit",
  aboutTitle: "About the name", aboutText: "Eiya! (えいや！) is what people in Japan shout when they stop hesitating and go for it. EiyaOpt adds the proof: the red seal means that no better plan exists.",
  startGuide: "Answer three questions", startGuideText: "The easiest start",
  back: "Back", next: "Next", guideStep: "{0} of 3", guideGoal: "What do you want?", guideMax: "More profit or effect", guideMin: "Less cost or effort",
  guideItems: "What are you deciding about?", guideItemsMax: "One per line: a name and its profit for one unit.", guideItemsMin: "One per line: a name and its cost for one unit.", guideItemsExample: "chair 45\ndesk 70",
  guideKind: "How is it counted?", guideLimits: "What is limited?", guideNeeds: "What is the least you need?", guideLimitsText: "One per line: a name and the amount.", guideLimitsExample: "wood 100\nhours 90",
  guideUse: "How much does one unit take or give?", guideLine: "No number found in “{0}”. Write it like “chair 45”.", guideEmpty: "Enter at least one.",
  startAI: "Create with AI", startAIText: "Describe it in words",
  startFile: "Open a model", startFileText: ".eiya, .xlsx, .lp, .mps, .json",
  startBlank: "Start blank", startBlankText: "An empty table",
  templates: "Common decisions", untitled: "New model",
  table: "Table", formula: "Formula", json: "JSON", viewAs: "Model view",
  goal: "Goal", maximize: "Maximize", minimize: "Minimize", direction: "Direction of the goal",
  decisions: "Decisions", decisionsHint: "What to determine",
  limits: "Limits", limitsHint: "Budget, time, stock",
  addVariable: "Add decision", addConstraint: "Add limit",
  name: "Name", kind: "Type", lower: "Minimum", upper: "Maximum", effect: "Effect per unit", relation: "Relation", limit: "Limit", per: "per {0}", actions: "Actions",
  continuous: "Any amount", integer: "Whole number", binary: "Yes / no",
  none: "None", remove: "Remove {0}", coefficient: "{0}: coefficient of {1}", fieldOf: "{0}: {1}",
  quadraticNote: "The goal contains squares or products. Edit them in the Formula view.", editFormula: "Edit as formula",
  largeModel: "This model has {0} variables and {1} limits, too many to show as a table.",
  formulaHint: "One statement per line, such as “wood: 2 chair + 5 desk <= 100”. Whole numbers: “int chair”. Yes / no: “bin chair”.",
  sourceLabel: "Model source", applied: "Applied",
  solve: "Solve", solving: "Solving", stop: "Stop here", stopHint: "Keeps the best plan found so far",
  result: "Result", noResult: "Not solved yet", noResultText: "Solve to see the best plan.",
  stale: "The model has changed. Solve again to update.",
  optimal: "Optimal", feasible: "Feasible", infeasible: "Limits conflict", unbounded: "No limit",
  infeasible_or_unbounded: "No solution", limitStatus: "Time ran out", error: "Error",
  answer: "Plan", conditions: "Limits", graph: "Chart", details: "Details", resultView: "Result view",
  value: "Value", contribution: "Contribution", used: "Used", room: "Room left", usage: "Usage", tight: "No room", showZero: "Show zero values",
  andMore: "Export to see {0} more.",
  suggest: "Suggest what to relax", suggestTitle: "These changes make a plan possible", applyAll: "Apply all", noSuggestion: "Relaxing limits does not help. Check the minimum and maximum values.",
  changeFromTo: "{0}: {1} → {2}", suggestNote: "The smallest total change.",
  progress: "Progress", bestSoFar: "Best found", bound: "Theoretical limit", seconds: "seconds", region: "Possible combinations", bestPoint: "Best point",
  sceneTree: "Branch and cut", sceneTreeText: "Height is the best value a branch can still reach. At the upper glass it is cut off.",
  scenePopulation: "Quasi-quantum annealing (QQA)", scenePopulationText: "Every point is a variable. The disc in the middle is undecided and splits into 1 above and 0 below.",
  sceneRace: "Solver race", sceneRaceText: "The proof is complete when both meet.",
  sceneHelp: "Drag to turn, or use the arrow keys.", openBranch: "Open branch", cutOff: "Cut off", openBranches: "Open", cuts: "Cuts", undecided: "Undecided", replicas: "Energy of the replicas", variables: "Variables",
  replay: "Replay", expand: "Fill the window", asChart: "Show as a chart", as3d: "Show in 3D",
  dataTable: "Show the numbers", noGraph: "No chart for this result.",
  engine: "Method", elapsed: "Time", gap: "Possible improvement", verified: "Verification", passed: "Passed", nodes: "Search nodes", members: "Parallel methods",
  whatIf: "What if a limit changes", whatIfText: "Drag to solve again. The model stays as it is.", useThis: "Use this limit", reset: "Reset", change: "{0} ({1})", same: "No change",
  others: "Find other plans", separator: ", ", othersTitle: "Different plans of similar value", othersText: "Within 5% of the best value and as different as possible.", noOthers: "No different plan lies within 5%.", plan: "Plan {0}", moreChanges: "{0} more",
  gpu: "GPU", gpuNone: "None found. Solving uses the CPU", gpuReady: "{0} is available", saveScenario: "Add to compare", scenarioSaved: "Added “{0}” to Compare", view: "View",
  compareTitle: "Compare what-ifs", compareText: "Results side by side, or the effect of one number.",
  saved: "Saved results", noScenarios: "No saved results yet", noScenariosText: "Choose “Add to compare” on a result to keep it here.",
  restore: "Open this model", delete: "Delete", sweep: "Move one number", sweepWhat: "Number to move", from: "From", to: "To", run: "Run",
  sweepResult: "Goal value by {0}", sweepGap: "Where the line is missing, no plan meets every limit.", limitOf: "limit of “{0}”", effectOf: "effect of “{0}”",
  noSweep: "Create a model with at least one limit first.", noPlan: "No plan",
  connectTitle: "Use EiyaOpt from your AI", connectText: "Works with every AI app that supports MCP. Solving happens on this computer.",
  client: "AI app", copy: "Copy", copied: "Copied", openApp: "Add to {0}",
  tryAsking: "Then try asking", example: "“A chair earns 45 and a desk 70. I have 100 wood and 90 hours. A chair takes 2 wood and 3 hours, a desk 5 and 2. How many of each should I make? Use EiyaOpt.”",
  noMcp: "MCP is off on this server. Install it with pip install \"eiyaopt[studio]\".",
  httpNote: "Available while the Studio is running.", chatgptNote: "ChatGPT needs a server published over HTTPS. Set EIYAOPT_TOKEN there and register this URL as a connector.",
  aiTitle: "Create with AI", aiStep1: "Describe the decision", aiPlaceholder: "Example: We ship goods from two warehouses to three stores. Freight costs…",
  aiStep2: "Copy the request into the AI you use", aiCopy: "Copy request", aiStep3: "Paste the reply", aiPaste: "Paste the whole reply here", aiImport: "Create model", aiPrivacy: "EiyaOpt never sends this text anywhere.",
  appearance: "Appearance", system: "Automatic", light: "Light", dark: "Dark", language: "Language", autoSolve: "Solve after each change", autoSolveText: "For small models",
  timeLimit: "Time limit (seconds)", threads: "Cores to use", threadsText: "0 is automatic. 1 repeats the same steps every time", method: "Method", methodAuto: "Automatic (recommended)", methodPortfolio: "Several methods in parallel", clearData: "Clear saved data", clearDataText: "Removes recent models and compared results from this browser", clear: "Clear", cleared: "Cleared", undo: "Undo",
  shortcuts: "Keyboard shortcuts", commands: "Search commands", redo: "Redo", exportAs: "Export", exportMenu: "Export and share",
  exportText: "Formula text (.eiya)", exportJson: "Model JSON", exportExcel: "Excel (.xlsx)", exportReport: "Report (HTML)", copyTable: "Copy result as a table", exportLp: "LP format", exportMps: "MPS format", exportPython: "Python code", exportCsv: "Result CSV", exportResult: "Result JSON", copyLink: "Copy link with this model", print: "Print the result",
  noResults: "No matches", close: "Close", cancel: "Cancel", newModel: "New model", help: "Help", dropHere: "Drop to open", more: "More",
  fileTooLarge: "This file is too large", offline: "EiyaOpt is not responding. Reopen the app.", tokenTitle: "Access token", tokenText: "Enter the EIYAOPT_TOKEN set on this server.", signIn: "Connect",
  badNumber: "Enter a number", needName: "Enter a name", duplicate: "“{0}” is already used", badBounds: "The minimum exceeds the maximum", binaryBounds: "Yes / no values allow only 0 or 1", modelName: "Model name", pasted: "Table pasted", linkTooLong: "The model is too large for a link. Export a file instead.", stopped: "Best plan found so far",
  plan: "Plan", planPlaceholder: "Describe it in your own words. Drop your spreadsheets and documents here.", planStart: "Find the best plan", addFiles: "Add files", tryExample: "Try:", unknownFile: "This type of file is not supported",
  startOther: "Other ways to start", planRunning: "Working on your plan", stopPlan: "Stop", again: "Try again",
  step_read: "Read the material", step_understand: "Understand the task", step_model: "Write the model", step_solve: "Find the best plan", step_review: "Check and explain",
  tableOf: "{0} · {1} rows", loadingAI: "Starting {0}", writing: "{0} characters written", correcting: "Correcting its model ({0})", sizeOf: "{0} decisions, {1} limits",
  askTitle: "One more thing", goOn: "Continue", youDecide: "Use sensible assumptions",
  openModel: "Open model", newPlan: "New plan", thanToday: "today’s plan", thanByHand: "a plan made step by step by hand",
  moreThan: "{0} more than {1}.", lessThan: "{0} less than {1}.", keepsRules: "Today’s plan breaks rules. This is the best plan that keeps them all.", alreadyBest: "Today’s plan is already the best one. Now it is certain.", sameAsByHand: "Working step by step by hand gives the same value. Now it is certain.",
  todayPlan: "Today", byHandPlan: "By hand", bestPlan: "Best plan", todayBreaks: "Today’s plan breaks: {0}", notProven: "Time ran out before the proof. At most {0}% better is possible.",
  nothingChosen: "Nothing here in the best plan.", notChosen: "{0} not chosen", yes: "Yes",
  timeSaved: "Time saved", tookSeconds: "This plan took {0} seconds.", minutesByHand: "Minutes by hand", howOften: "How often", daily: "Every workday", weekly: "Weekly", monthly: "Monthly", yearly: "Yearly", savesHours: "Saves {0} hours a year.", enterMinutes: "Enter how long it takes by hand.",
  usageTitle: "Use of limits", howRead: "How it was read", doubtIdle: "This plan never uses “{0}”. Is a rule missing?", doubtToday: "The best plan equals today’s plan. Check that today’s plan was not taken as a rule.", secondDraft: "Draft {0}, to compare the results", draftsAgree: "Two independent drafts of the model gave the same result.", draftsDiffer: "Independent drafts of the model gave different results. Check the rules below, or choose a stronger AI.", missed: "Not reflected in the plan: {0}", unused: "Columns that play no part: {0}", unfounded: "Numbers that are not in your material: {0}", assumed: "Assumed", pleaseCheck: "Please check", rulesUsed: "Rules and recipe ({0})",
  changeTitle: "Change something", changePlaceholder: "Ann cannot work on Monday", changeWord: "Change", change2: "Plan again", newData: "Use new data", newDataText: "Same rules, new files, no AI needed.", repeatTitle: "Repeat with new data",
  impossibleTitle: "The rules contradict each other",
  aiSetup: "Your AI", aiSetupText: "Reads documents and writes the model", choose: "Choose", showHow: "Show how", aiChoose: "Choose an AI", aiHere: "{0} · private", aiThere: "{0} · cloud",
  aiUse: "Use", aiModel: "Model", aiLocal: "On this computer", aiLocalText: "Private and free. Nothing leaves this computer.", aiLocalNone: "Not available for this computer.", aiDownload: "{0} (download {1})", downloading: "Downloading",
  aiClaudeText: "The strongest choice. Your material is sent to Anthropic.", aiKey: "API key", aiKeyKept: "Saved", aiKeyOptional: "Key, if needed",
  aiServer: "Another server", aiServerText: "Any server with the OpenAI chat protocol.", aiFound: "Running now: {0}", aiManaged: "This server uses {0}.", aiNone: "The operator of this server has not set up an AI.", aiPasteInstead: "Copy and paste with a chat app instead",
};
const TABLES = { ja: JA, en: EN };
let lang = "en";
export const language = () => lang;
export function setLanguage(value) {
  lang = TABLES[value] ? value : "en";
  document.documentElement.lang = lang;
}
export const t = (key, ...values) =>
  (TABLES[lang][key] ?? key).replace(/\{(\d)\}/g, (_, i) => values[i] ?? "");

let patterns = null;
const compile = ([english, japanese]) => [new RegExp(`^${english
  .replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\{(\d)\}/g, "(?<v$1>[\\s\\S]+?)")}$`), japanese];
// Messages arrive from the library in English. Show them in the language of the interface.
export function said(message) {
  if (lang !== "ja" || !message) return message;
  patterns ??= MESSAGES_JA.map(compile);
  for (const [pattern, japanese] of patterns) {
    const found = pattern.exec(message);
    if (found) return japanese.replace(/\{(\d)\}/g, (_, i) => said(found.groups[`v${i}`]));
  }
  return message;
}

export function format(x, digits = 4) {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  if (x !== 0 && (Math.abs(x) < 1e-4 || Math.abs(x) >= 1e12)) return x.toExponential(3);
  return x.toLocaleString(lang === "ja" ? "ja-JP" : "en-US", { maximumFractionDigits: digits });
}
// Accept 1,000 and full-width digits. null means empty, NaN means invalid.
export function parseNumber(text) {
  const clean = text.normalize("NFKC").replace(/[\s,]/g, "").replace("−", "-");
  if (!clean) return null;
  return /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(clean) ? Number(clean) : NaN;
}
