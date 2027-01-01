"use strict";
const { app, BrowserWindow } = require("electron");
const path = require("node:path");
if (!app.isPackaged || !/^StockElectron[0-9a-f]{32}$/.test(process.env.ELECTRON_STOCK_DESKTOP || "")) {
  throw new Error("Only the disposable packaged fixture is supported.");
}
app.setPath("userData", process.env.ELECTRON_STOCK_PROFILE);
app.disableHardwareAcceleration();
let host;
app.whenReady().then(async () => {
  host = new BrowserWindow({
    width: 680, height: 620, show: false, skipTaskbar: true,
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false,
                      spellcheck: false, devTools: false }
  });
  host.setMenu(null);
  await host.loadFile(path.join(__dirname, "index.html"));
  host.showInactive();
  setTimeout(() => app.quit(), 60000);
});
