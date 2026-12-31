"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { randomUUID } = require("node:crypto");

function snapshot(api, mode, now = Date.now()) {
  const state = { schema: "bcu.vscode.1", mode, updated_ms: now };
  if (mode === "stopped") return state;
  if (!api.workspace.isTrusted || api.env.remoteName) throw new Error("Local trusted workspace required");
  state.workspace_folders = api.workspace.workspaceFolders?.length ?? 0;
  state.visible_editors = api.window.visibleTextEditors.length;
  state.active = null;
  const editor = api.window.activeTextEditor;
  if (!editor) return state;
  const document = editor.document;
  const diagnostics = { error: 0, warning: 0, information: 0, hint: 0 };
  for (const item of api.languages.getDiagnostics(document.uri)) {
    switch (item.severity) {
      case api.DiagnosticSeverity.Error: diagnostics.error++; break;
      case api.DiagnosticSeverity.Warning: diagnostics.warning++; break;
      case api.DiagnosticSeverity.Information: diagnostics.information++; break;
      case api.DiagnosticSeverity.Hint: diagnostics.hint++; break;
    }
  }
  state.active = {
    language: /^[a-zA-Z0-9_.+#-]{1,64}$/.test(document.languageId) ? document.languageId : "other",
    dirty: document.isDirty,
    lines: document.lineCount,
    line: editor.selection.active.line + 1,
    column: editor.selection.active.character + 1,
    diagnostics,
  };
  return state;
}

function publish(filename, state) {
  const folder = path.dirname(filename);
  fs.mkdirSync(folder, { recursive: true });
  const temp = path.join(folder, randomUUID() + ".tmp");
  const fd = fs.openSync(temp, "wx", 0o600);
  try {
    try {
      fs.writeFileSync(fd, JSON.stringify(state));
    } finally {
      fs.closeSync(fd);
    }
    fs.renameSync(temp, filename);
  } catch (error) {
    fs.rmSync(temp, { force: true });
    throw error;
  }
}

function session(write, onError, clock = globalThis) {
  let timer;
  let current;
  function clear() {
    if (timer !== undefined) clock.clearInterval(timer);
    timer = undefined;
    current = undefined;
  }
  function stop() {
    clear();
    write("stopped");
  }
  function start(mode) {
    clear();
    write(mode);
    current = mode;
    if (mode === "live") {
      timer = clock.setInterval(() => {
        try {
          write("live");
        } catch {
          try { stop(); } catch { /* The reader independently enforces expiry. */ }
          onError();
        }
      }, 10000);
    }
  }
  return {
    start,
    stop,
    dispose() {
      if (current) stop();
    },
  };
}

module.exports = { snapshot, publish, session };
