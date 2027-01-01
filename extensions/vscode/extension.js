"use strict";

const vscode = require("vscode");
const path = require("node:path");
const { publish, snapshot } = require("./status");

function activate(context) {
  const storage = context.globalStorageUri;
  function command(name, mode) {
    context.subscriptions.push(vscode.commands.registerCommand(name, () => {
      try {
        if (!["file", "vscode-userdata"].includes(storage.scheme) || vscode.env.remoteName ||
            storage.authority || !path.isAbsolute(storage.fsPath)) throw new Error("Local only");
        const filename = path.join(storage.fsPath, "status.json");
        publish(filename, snapshot(vscode, mode));
        void vscode.window.showInformationMessage(mode === "manual"
          ? "BCU status published once. Expires in five minutes."
          : "BCU status sharing stopped.");
        return { ok: true };
      } catch (error) {
        void vscode.window.showErrorMessage("BCU status unavailable. Check local storage and workspace trust.");
        return { ok: false, reason: error.code || error.name, scheme: storage.scheme };
      }
    }));
  }
  command("bcu.publishSnapshot", "manual");
  command("bcu.stop", "stopped");
}

module.exports = { activate };
