"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { randomUUID } = require("node:crypto");

function emptyCounts() {
  return { error: 0, warning: 0, information: 0, hint: 0 };
}

function countBySeverity(api, items) {
  const counts = emptyCounts();
  for (const item of items) {
    switch (item.severity) {
      case api.DiagnosticSeverity.Error: counts.error++; break;
      case api.DiagnosticSeverity.Warning: counts.warning++; break;
      case api.DiagnosticSeverity.Information: counts.information++; break;
      case api.DiagnosticSeverity.Hint: counts.hint++; break;
    }
  }
  return counts;
}

function workspaceDiagnostics(api) {
  const totals = emptyCounts();
  const files = emptyCounts();
  let affected = 0;
  // Only aggregate known diagnostics. Do not open documents or start a workspace scan.
  for (const [uri, items] of api.languages.getDiagnostics()) {
    if (uri.scheme !== "file" || !api.workspace.getWorkspaceFolder(uri)) continue;
    const counts = countBySeverity(api, items);
    if (!Object.values(counts).some(Boolean)) continue;
    affected++;
    for (const severity of Object.keys(totals)) {
      totals[severity] += counts[severity];
      if (counts[severity] > 0) files[severity]++;
    }
  }
  return { affected_files: affected, totals, files_by_severity: files };
}

function snapshot(api, mode, now = Date.now()) {
  const state = { schema: "bcu.vscode.2", mode, updated_ms: now };
  if (mode === "stopped") return state;
  if (!api.workspace.isTrusted || api.env.remoteName) throw new Error("Local trusted workspace required");
  state.workspace_folders = api.workspace.workspaceFolders?.length ?? 0;
  state.workspace_diagnostics = workspaceDiagnostics(api);
  state.visible_editors = api.window.visibleTextEditors.length;
  state.active = null;
  const editor = api.window.activeTextEditor;
  if (!editor) return state;
  const document = editor.document;
  const diagnostics = countBySeverity(api, api.languages.getDiagnostics(document.uri));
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
