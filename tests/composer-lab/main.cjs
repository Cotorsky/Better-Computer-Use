"use strict";
// The test editor reports its own state through the Electron application log.
// There is no command channel, injected preload or automation callback.
const { app, BrowserWindow } = require("electron");
const fs = require("node:fs");
const path = require("node:path");
const profile = process.env.ELECTRON_STOCK_PROFILE;
if (!profile || !path.isAbsolute(profile) || !/^StockElectron[0-9a-f]{32}$/.test(
    process.env.ELECTRON_STOCK_DESKTOP || "")) throw new Error("Private sample only");
const root = path.dirname(profile);
const config = JSON.parse(fs.readFileSync(path.join(root, "fixture.json"), "utf8"));
if (!["none","short","box","editable","bare","pm"].includes(config.focus)) throw new Error("Fixed sample only");
app.setPath("userData", profile);
app.disableHardwareAcceleration();
let window;
app.whenReady().then(async () => {
  window = new BrowserWindow({show: false, skipTaskbar: true, width: 720, height: 590,
    webPreferences: { nodeIntegration: false, contextIsolation: true, sandbox: true, spellcheck: false }});
  window.setMenu(null);
  window.webContents.on("console-message", (evt, level, msg) => {
    const line = evt.message || msg;
    if (typeof line === "string" && line.startsWith("LAB:") && line.length < 12288) {
      fs.appendFileSync(path.join(root, "signals.jsonl"), line.slice(4)+"\n");
    }
  });
  window.webContents.setWindowOpenHandler(() => ({action:"deny"}));
  window.webContents.on("will-navigate", event => event.preventDefault());
  await window.loadFile(path.join(__dirname, "index.html"));
  window.showInactive();
  setTimeout(() => app.quit(), 105000);
});
