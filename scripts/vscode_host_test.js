"use strict";

const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const vscode = require("vscode");

exports.run = async () => {
  const root = path.dirname(__dirname);
  const result = path.join(root, "test-result.json");
  const note = (stage, ok = false) => fs.writeFileSync(result, JSON.stringify({ stage, ok }));
  note("checking isolated workspace");
  const folders = vscode.workspace.workspaceFolders;
  assert.equal(folders?.length, 1);
  note("checking temporary folder identity");
  const workspace = path.join(root, "test-workspace");
  assert.equal(path.relative(workspace, folders[0].uri.fsPath), "");
  note("checking trust for synthetic folder");
  assert.equal(vscode.workspace.isTrusted, true);

  note("checking isolated extension directory");
  const id = "better-computer-use.better-computer-use-status";
  const target = vscode.extensions.getExtension(id);
  assert.ok(target);
  const file = path.join(root, "profile", "User", "globalStorage", id, "status.json");
  assert.equal(fs.existsSync(file), false);
  assert.equal(path.relative(path.join(root, "extensions"), path.dirname(target.extensionPath)), "");
  const uri = vscode.Uri.file(path.join(workspace, "sample.txt"));
  const diagnostics = vscode.languages.createDiagnosticCollection("bcu-fixture");
  try {
    note("publishing one snapshot");
    const doc = await vscode.workspace.openTextDocument(uri);
    await vscode.window.showTextDocument(doc);
    const range = new vscode.Range(0, 0, 0, 1);
    diagnostics.set(uri, [new vscode.Diagnostic(range, "private diagnostic", vscode.DiagnosticSeverity.Error)]);
    const receipt = await vscode.commands.executeCommand("bcu.publishSnapshot");
    note("validating snapshot data " + JSON.stringify(receipt));
    assert.ok(receipt.ok);
    assert.ok(target.isActive);
    if (!fs.existsSync(file)) {
      const alternatives = fs.readdirSync(path.join(root, "profile"), { recursive: true })
        .filter(p => p.endsWith("status.json"));
      note("snapshot path mismatch " + JSON.stringify(alternatives));
    }
    const files = [file];
    const raw = fs.readFileSync(files[0], "utf8");
    note("snapshot field check");
    assert.doesNotMatch(raw, /sample\.txt|private diagnostic|BCU synthetic fixture/);
    const state = JSON.parse(raw);
    note("snapshot shape " + JSON.stringify([state.mode, state.active?.diagnostics?.error, state.workspace_diagnostics?.totals?.error]));
    assert.equal(state.mode, "manual");
    assert.equal(state.active.diagnostics.error, 1);
    assert.equal(state.workspace_diagnostics.totals.error, 1);
    assert.equal(state.workspace_diagnostics.affected_files, 1);
    note("checking refreshed diagnostics");
    diagnostics.clear();
    assert.equal(fs.readFileSync(file, "utf8"), raw);
    await vscode.commands.executeCommand("bcu.publishSnapshot");
    const clean = JSON.parse(fs.readFileSync(files[0], "utf8"));
    assert.equal(clean.workspace_diagnostics.totals.error, 0);
    assert.equal(clean.active.diagnostics.error, 0);
    note("checking stop");
    await vscode.commands.executeCommand("bcu.stop");
    assert.equal(JSON.parse(fs.readFileSync(files[0], "utf8")).mode, "stopped");
    note("activation, diagnostics 1 to 0, filtering and stop verified", true);
  } finally {
    diagnostics.dispose();
  }
};
