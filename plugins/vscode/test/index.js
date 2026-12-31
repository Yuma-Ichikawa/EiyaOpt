// Runs inside VS Code: code --extensionDevelopmentPath=plugins/vscode --extensionTestsPath=plugins/vscode/test
const assert = require("node:assert");
const vscode = require("vscode");

const until = async (what, test) => {
  for (let i = 0; i < 200; i += 1) {
    if (test()) return;
    await new Promise(resolve => { setTimeout(resolve, 100); });
  }
  throw new Error(`Timed out: ${what}`);
};

exports.run = async () => {
  await vscode.workspace.getConfiguration("eiyaopt").update("command", process.env.EIYAOPT_COMMAND || "eiyaopt", true);
  const document = await vscode.workspace.openTextDocument({ language: "eiya", content: "max: x + y\na: x + <= 3\n" });
  const editor = await vscode.window.showTextDocument(document);
  const { panels, status } = await vscode.extensions.getExtension("yuma-ichikawa.eiyaopt").activate();
  const found = () => vscode.languages.getDiagnostics(document.uri);
  await until("the mistake is shown", () => found().length === 1);
  assert.strictEqual(found()[0].range.start.line, 1);
  await editor.edit(edit => edit.replace(new vscode.Range(0, 0, 9, 0), "max: 45 a + 70 b\nwood: 2 a + 5 b <= 100\nlabor: 3 a + 2 b <= 90\nint a, b\n"));
  await until("the mistake is gone", () => found().length === 0);
  await vscode.commands.executeCommand("eiyaopt.solve");
  const [panel] = panels.values();
  await until("the plan is shown", () => panel.webview.html.includes("1,760"));
  assert.match(status.text, /1,760/);
  await editor.edit(edit => edit.insert(new vscode.Position(4, 0), "a <= 3\n"));
  await until("the plan follows", () => panel.webview.html.includes("1,420"));
  const links = await vscode.commands.executeCommand("vscode.executeCodeLensProvider", document.uri);
  assert.strictEqual(links.length, 1);
};
