"use strict";
// Deliberately no automation receiver, renderer bridge or injected preload.
const { app, BrowserWindow } = require("electron");
const path = require("node:path");
const profile = process.env.ELECTRON_STOCK_PROFILE;
if (!profile || !path.isAbsolute(profile) || !/^StockElectron[0-9a-f]{32}$/.test(
    process.env.ELECTRON_STOCK_DESKTOP || "")) {
  throw new Error("Run this fixture using the isolated test launcher.");
}
app.setPath("userData", profile);
app.disableHardwareAcceleration();
let window;
app.whenReady().then(async () => {
  window = new BrowserWindow({
    show: false, skipTaskbar: true, width: 680, height: 520,
    webPreferences: {
      nodeIntegration: false, contextIsolation: true, sandbox: true, spellcheck: false,
    },
  });
  window.setMenu(null);
  await window.loadFile(path.join(__dirname, "index.html"));
  window.showInactive();
  setTimeout(() => app.quit(), 45000);
});
