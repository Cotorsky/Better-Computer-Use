"use strict";

const vscode = require("vscode");
const path = require("node:path");
const { publish, session, snapshot } = require("./status");

let sharing;

function activate(context) {
  const storage = context.storageUri ?? context.globalStorageUri;
  const filename = path.join(storage.fsPath, context.storageUri ? "status.json" : "status-" + process.pid + ".json");
  const bar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 50);
  bar.text = "$(broadcast) BCU Live";
  bar.tooltip = "Stop publishing local editor status";
  bar.command = "bcu.stop";
  context.subscriptions.push(bar);
  function reportFailure() {
    bar.hide();
    void vscode.window.showErrorMessage("BCU status unavailable. Check local storage and workspace trust.");
  }
  sharing = session(mode => {
    if (storage.scheme !== "file") throw new Error("Local storage required");
    publish(filename, snapshot(vscode, mode));
  }, reportFailure);

  function command(name, callback) {
    context.subscriptions.push(vscode.commands.registerCommand(name, async () => {
      try { await callback(); } catch { reportFailure(); }
    }));
  }
  function showPath() {
    void vscode.window.showInformationMessage("BCU_VSCODE_SNAPSHOT = " + filename);
  }
  command("bcu.publishSnapshot", () => {
    sharing.start("manual");
    bar.hide();
    showPath();
  });
  command("bcu.startLive", async () => {
    const accept = "Share status";
    const choice = await vscode.window.showInformationMessage(
      "Publish editor status locally every 10 seconds until stopped or this window closes?",
      { modal: true, detail: "Shares language, cursor position, unsaved state, and editor and workspace diagnostic counts. Excludes source, file names and diagnostic messages." },
      accept
    );
    if (choice !== accept) return;
    sharing.start("live");
    bar.show();
    showPath();
  });
  command("bcu.stop", () => {
    sharing.stop();
    bar.hide();
  });
}

function deactivate() {
  try { sharing?.dispose(); } catch { /* Expiry also covers forced termination. */ }
}

module.exports = { activate, deactivate };
