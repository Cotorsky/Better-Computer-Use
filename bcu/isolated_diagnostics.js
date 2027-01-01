"use strict";

// This file is the fixed extension-test entry point. The sample is data in a
// separate file, never command-line input, an extension, a task or JavaScript.
const fs = require("node:fs");
const path = require("node:path");
const vscode = require("vscode");
const root = path.dirname(__dirname);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

class Refusal extends Error {}

function assertPrivateScope() {
  if (vscode.env.remoteName || vscode.workspace.workspaceFolders?.length || vscode.workspace.workspaceFile) {
    throw new Refusal("HOST_SCOPE_MISMATCH");
  }
  const bundled = path.join(vscode.env.appRoot, "extensions");
  for (const extension of vscode.extensions.all) {
    if (!extension.isActive || extension.extensionPath === __dirname) continue;
    const relative = path.relative(bundled, extension.extensionPath);
    if (relative.startsWith("..") || path.isAbsolute(relative)) throw new Refusal("HOST_SCOPE_MISMATCH");
  }
}

function summarize(items) {
  const counts = { error: 0, warning: 0, information: 0, hint: 0 };
  const issues = [];
  for (const entry of items) {
    if (!Object.hasOwn(counts, entry.severity)) continue;
    counts[entry.severity]++;
    if (issues.length < 64) {
      // Diagnostic messages can quote source code, secrets or host file paths.
      const raw = entry.code?.value ?? entry.code;
      issues.push({
        severity: entry.severity, line: entry.line + 1, column: entry.column + 1,
        code: Number.isInteger(raw) && raw >= 0 ? raw : null,
      });
    }
  }
  return { counts, issues };
}

async function jsonDiagnostics(source) {
  const extension = vscode.extensions.getExtension("vscode.json-language-features");
  if (!extension || path.relative(path.join(vscode.env.appRoot, "extensions", "json-language-features"),
                                  extension.extensionPath) !== "") {
    throw new Refusal("LANGUAGE_UNAVAILABLE");
  }
  const download = vscode.workspace.getConfiguration("json").get("schemaDownload.enable");
  if (download !== false) throw new Refusal("HOST_SCOPE_MISMATCH");
  await extension.activate();
  // Wait for a genuine error beyond the final sample's line count. A new, empty
  // diagnostic list alone is not evidence that the provider ever started.
  const uri = vscode.Uri.file(path.join(root, "sample.json"));
  const lines = source.split(/\r\n?|\n/).length;
  fs.writeFileSync(uri.fsPath, "\n".repeat(lines + 2) + '{"probe": }', { flag: "wx" });
  const doc = await vscode.workspace.openTextDocument(uri);
  if (doc.languageId !== "json") throw new Refusal("LANGUAGE_UNAVAILABLE");
  await vscode.window.showTextDocument(doc, { preview: false });
  const read = () => vscode.languages.getDiagnostics(uri);
  const probeDeadline = Date.now() + 10000;
  while (!read().some(d => d.severity === vscode.DiagnosticSeverity.Error && d.range.start.line > lines)) {
    if (Date.now() > probeDeadline) throw new Refusal("PROBE_FAILED");
    await sleep(100);
  }
  let changed = 0;
  const subscription = vscode.languages.onDidChangeDiagnostics(event => {
    if (event.uris.some(item => item.toString() === uri.toString())) changed = Date.now();
  });
  try {
    const edits = new vscode.WorkspaceEdit();
    edits.replace(uri, new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length)), source);
    if (!(await vscode.workspace.applyEdit(edits)) || !(await doc.save())) {
      throw new Refusal("DIAGNOSTICS_INCOMPLETE");
    }
    const start = Date.now();
    while (!changed || Date.now() - changed < 500 || Date.now() - start < 1500) {
      if (Date.now() - start > 7500) throw new Refusal("DIAGNOSTICS_INCOMPLETE");
      await sleep(100);
    }
    const results = read();
    if (results.some(item => item.range.start.line >= lines)) {
      throw new Refusal("DIAGNOSTICS_INCOMPLETE");
    }
    // Never misreport syntactically invalid JSON as clean during a provider race.
    try { JSON.parse(source); } catch {
      if (!results.length) throw new Refusal("DIAGNOSTICS_INCOMPLETE");
    }
    const levels = ["error", "warning", "information", "hint"];
    return results.map(item => ({
      severity: levels[item.severity], code: item.code,
      line: item.range.start.line, column: item.range.start.character,
    }));
  } finally {
    subscription.dispose();
  }
}

function scriptDiagnostics(language, source) {
  // Use the installed editor's own compiler, with a closed virtual file system.
  // Do not launch tsserver or resolve imports, package metadata, or external files.
  const lib = path.join(vscode.env.appRoot, "extensions", "node_modules", "typescript", "lib");
  const compiler = path.join(lib, "typescript.js");
  if (!fs.existsSync(compiler)) throw new Refusal("LANGUAGE_UNAVAILABLE");
  const ts = require(compiler);
  const js = language === "javascript";
  const filename = js ? "/sample/main.js" : "/sample/main.ts";
  function readFile(file) {
    if (file === filename) return source;
    if (!/^\/sample\/lib\/lib(?:\.[a-zA-Z0-9_-]+)*\.d\.ts$/.test(file)) return undefined;
    const target = path.join(lib, path.posix.basename(file));
    return fs.existsSync(target) ? fs.readFileSync(target, "utf8") : undefined;
  }
  const host = {
    getSourceFile(file, target) {
      const data = readFile(file);
      return data === undefined ? undefined : ts.createSourceFile(file, data, target, true);
    },
    getDefaultLibFileName: () => "/sample/lib/lib.es2022.full.d.ts",
    getCurrentDirectory: () => "/sample",
    getCanonicalFileName: name => name,
    useCaseSensitiveFileNames: () => true,
    getNewLine: () => "\n",
    getDirectories: () => [],
    fileExists: file => readFile(file) !== undefined,
    readFile,
    writeFile: () => { throw new Refusal("HOST_SCOPE_MISMATCH"); },
  };
  const options = {
    noEmit: true, noResolve: true, types: [], allowJs: js, checkJs: js,
    strict: !js, skipLibCheck: true, target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ESNext,
  };
  const program = ts.createProgram([filename], options, host);
  const document = program.getSourceFile(filename);
  if (!document || program.getGlobalDiagnostics().some(d => d.category === ts.DiagnosticCategory.Error)) {
    throw new Refusal("LANGUAGE_UNAVAILABLE");
  }
  const results = [...program.getSyntacticDiagnostics(document), ...program.getSemanticDiagnostics(document)];
  const levels = ["warning", "error", "hint", "information"];
  return results.map(item => {
    const location = document.getLineAndCharacterOfPosition(item.start ?? 0);
    return { severity: levels[item.category], code: item.code,
             line: location.line, column: location.character };
  });
}

exports.run = async () => {
  let result;
  try {
    assertPrivateScope();
    const { language, source } = JSON.parse(fs.readFileSync(path.join(root, "request.json"), "utf8"));
    if (typeof source !== "string" || !["json", "typescript", "javascript"].includes(language)) {
      throw new Refusal("SAMPLE_NOT_SUPPORTED");
    }
    const issues = language === "json" ? await jsonDiagnostics(source) : scriptDiagnostics(language, source);
    assertPrivateScope();
    result = { ok: true, language, version: vscode.version, ...summarize(issues) };
  } catch (error) {
    result = { ok: false, error: error instanceof Refusal ? error.message : "HOST_FAILED" };
  }
  fs.writeFileSync(path.join(root, "result.json"), JSON.stringify(result), { flag: "wx" });
};
