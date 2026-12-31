// EiyaOpt in VS Code: mistakes while typing, and the plan next to the model.
// One `eiyaopt worker` process answers. It reads one JSON request per line and stays local.
const vscode = require("vscode");
const { spawn } = require("node:child_process");
const readline = require("node:readline");

class Worker {
  constructor() { this.process = null; this.waiting = []; }

  start() {
    const command = vscode.workspace.getConfiguration("eiyaopt").get("command");
    const child = spawn(command, ["worker"], { stdio: ["pipe", "pipe", "ignore"], windowsHide: true });
    this.process = child;
    const fail = message => {
      if (this.process !== child) return;
      this.process = null;
      for (const { reject } of this.waiting.splice(0)) reject(new Error(message));
    };
    child.on("error", error => fail(error.code === "ENOENT" ? "missing" : error.message));
    child.on("exit", () => fail("The solver process ended"));
    child.stdin.on("error", () => {});
    readline.createInterface({ input: child.stdout }).on("line", line => {
      const { type, data } = JSON.parse(line);
      if (type === "result") this.waiting.shift()?.resolve(data);
      else if (type === "error" || type === "failure") this.waiting.shift()?.reject(new Error(data));
    });
  }

  ask(request) {
    if (!this.process) this.start();
    return new Promise((resolve, reject) => {
      this.waiting.push({ resolve, reject });
      this.process.stdin.write(`${JSON.stringify(request)}\n`);
    });
  }

  dispose() { const child = this.process; this.process = null; child?.kill(); }
}

let told = false;
async function missing() {
  if (told) return;
  told = true;
  const pick = await vscode.window.showWarningMessage("EiyaOpt is not installed, or VS Code cannot find it.", "How to install", "Set the path");
  if (pick === "How to install") vscode.env.openExternal(vscode.Uri.parse("https://github.com/Yuma-Ichikawa/EiyaOpt#get-started"));
  if (pick === "Set the path") vscode.commands.executeCommand("workbench.action.openSettings", "eiyaopt.command");
}

function activate(context) {
  const worker = new Worker();
  const problems = vscode.languages.createDiagnosticCollection("eiyaopt");
  const status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left);
  const panels = new Map(); // by address of the document
  const timers = new Map();
  const isModel = document => document.languageId === "eiya";

  function complain(document, message) {
    const at = /^Line (\d+): ([\s\S]*)$/.exec(message);
    const line = Math.min(at ? Number(at[1]) - 1 : 0, document.lineCount - 1);
    problems.set(document.uri, [new vscode.Diagnostic(document.lineAt(line).range, at ? at[2] : message, vscode.DiagnosticSeverity.Error)]);
  }

  // The latest text wins. Answers to older versions are dropped.
  async function check(document) {
    const { version } = document;
    const current = () => !document.isClosed && document.version === version;
    try {
      const { model, summary } = await worker.ask({ op: "convert", content: document.getText(), from: "text" });
      if (!current()) return undefined;
      problems.set(document.uri, (summary.advice || []).map(({ name, text, serious }) => {
        const start = Math.max(0, document.getText().indexOf(name));
        const range = document.lineAt(document.positionAt(start)).range;
        return new vscode.Diagnostic(range, text, serious ? vscode.DiagnosticSeverity.Warning : vscode.DiagnosticSeverity.Information);
      }));
      return model;
    } catch (error) {
      if (error.message === "missing") missing();
      else if (current()) complain(document, error.message);
      return undefined;
    }
  }

  async function show(document) {
    const { version } = document;
    const panel = panels.get(document.uri.toString());
    const model = await check(document);
    if (!panel || !model) return;
    status.text = "$(sync~spin) EiyaOpt";
    status.show();
    try {
      const limit = vscode.workspace.getConfiguration("eiyaopt").get("timeLimit");
      const lang = vscode.env.language.startsWith("ja") ? "ja" : "en";
      const { explanation, constraints, advice, calendar, ...result } = await worker.ask({ op: "solve", job: { model, time_limit: limit }, lang });
      if (document.version !== version) return;
      const { content } = await worker.ask({ op: "document", to: "html", model, result, lang });
      if (panels.get(document.uri.toString()) === panel) panel.webview.html = content;
      status.text = `$(${result.status === "optimal" ? "verified" : "info"}) EiyaOpt: ${explanation.headline}`;
    } catch (error) {
      status.text = "$(error) EiyaOpt";
      if (error.message !== "missing") complain(document, error.message);
    }
  }

  function schedule(document, delay = 400) {
    if (!isModel(document)) return;
    const key = document.uri.toString();
    clearTimeout(timers.get(key));
    timers.set(key, setTimeout(() => (panels.has(key) ? show(document) : check(document)), delay));
  }

  async function solve() {
    const document = vscode.window.activeTextEditor?.document;
    if (!document || !isModel(document)) return;
    const key = document.uri.toString();
    if (!panels.has(key)) {
      const title = document.uri.path.split("/").pop();
      const panel = vscode.window.createWebviewPanel("eiyaopt.plan", title, { viewColumn: vscode.ViewColumn.Beside, preserveFocus: true });
      panel.onDidDispose(() => panels.delete(key));
      panels.set(key, panel);
    }
    await show(document);
  }

  const lens = {
    provideCodeLenses(document) {
      const line = document.getText().split("\n").findIndex(x => /^\s*(max|min|最大化|最小化)/i.test(x));
      const command = { title: "$(play) Solve", command: "eiyaopt.solve" };
      return line < 0 ? [] : [new vscode.CodeLens(new vscode.Range(line, 0, line, 0), command)];
    },
  };
  context.subscriptions.push(worker, problems, status,
    vscode.commands.registerCommand("eiyaopt.solve", solve),
    vscode.languages.registerCodeLensProvider("eiya", lens),
    vscode.workspace.onDidOpenTextDocument(document => schedule(document, 0)),
    vscode.workspace.onDidChangeTextDocument(event => event.contentChanges.length && schedule(event.document)),
    vscode.workspace.onDidCloseTextDocument(document => problems.delete(document.uri)),
    vscode.workspace.onDidChangeConfiguration(event => { if (event.affectsConfiguration("eiyaopt.command")) { told = false; worker.dispose(); } }),
    { dispose() { for (const timer of timers.values()) clearTimeout(timer); } });
  for (const document of vscode.workspace.textDocuments) schedule(document, 0);
  return { panels, status };
}

module.exports = { activate, deactivate() {} };
