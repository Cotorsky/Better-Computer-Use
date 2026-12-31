"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { snapshot, session } = require("./status");

function fakeApi() {
  return {
    env: {},
    workspace: { isTrusted: true, workspaceFolders: [{ name: "secret-project" }] },
    window: {
      visibleTextEditors: [{}],
      activeTextEditor: {
        document: {
          uri: "file:///secret-document",
          languageId: "python", isDirty: true, lineCount: 100,
          getText() { throw new Error("must never read document content"); },
        },
        selection: { active: { line: 4, character: 1 } },
      },
    },
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2, Hint: 3 },
    languages: { getDiagnostics: () => [
      { severity: 0, message: "secret diagnostic" },
      { severity: 1, source: "secret provider" },
    ] },
  };
}

function fakeClock() {
  return {
    setInterval(fn, ms) {
      assert.equal(ms, 10000);
      assert.equal(this.next, undefined);
      this.next = fn;
      return 1;
    },
    clearInterval() { this.next = undefined; },
  };
}

test("exports counts without source, paths, labels or diagnostics text", () => {
  const state = snapshot(fakeApi(), "manual", 123);
  assert.equal(state.schema, "bcu.vscode.1");
  assert.equal(state.updated_ms, 123);
  assert.equal(state.active.line, 5);
  assert.equal(state.active.column, 2);
  assert.deepEqual(state.active.diagnostics, { error: 1, warning: 1, information: 0, hint: 0 });
  assert.doesNotMatch(JSON.stringify(state), /secret/);
});

test("no active editor and no remote or untrusted workspaces", () => {
  const api = fakeApi();
  api.window.activeTextEditor = undefined;
  assert.equal(snapshot(api, "live").active, null);
  api.env.remoteName = "ssh-remote";
  assert.throws(() => snapshot(api, "manual"));
  api.env.remoteName = undefined;
  api.workspace.isTrusted = false;
  assert.throws(() => snapshot(api, "live"));
  assert.deepEqual(snapshot(api, "stopped", 456), {
    schema: "bcu.vscode.1", mode: "stopped", updated_ms: 456,
  });
});

test("sharing starts off, manual mode has no timer and closing stops live updates", () => {
  const clock = fakeClock();
  const modes = [];
  const active = session(mode => modes.push(mode), assert.fail, clock);
  assert.deepEqual(modes, []);
  active.start("manual");
  assert.equal(clock.next, undefined);
  active.start("live");
  clock.next();
  active.start("live");
  active.dispose();
  assert.equal(clock.next, undefined);
  assert.deepEqual(modes, ["manual", "live", "live", "live", "stopped"]);
});

test("changing to manual or an I/O failure stops the timer", () => {
  const clock = fakeClock();
  let failed = false;
  let reject = false;
  const active = session(() => {
    if (reject) throw new Error("disk full");
  }, () => { failed = true; }, clock);
  active.start("live");
  active.start("manual");
  assert.equal(clock.next, undefined);
  active.start("live");
  reject = true;
  clock.next();
  assert.equal(clock.next, undefined);
  assert.equal(failed, true);
});
