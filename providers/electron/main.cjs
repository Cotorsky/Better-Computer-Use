"use strict";

// Opt-in integration for a trusted local Electron page. No Javascript strings from clients.
const { ipcMain } = require("electron");
const net = require("node:net");
const { timingSafeEqual, randomUUID } = require("node:crypto");

function attach(win, token, trustedURL) {
  if (!/^[0-9a-f]{64}$/.test(token) || !trustedURL.startsWith("file:///") ||
      win.webContents.getURL() !== trustedURL) throw Error("Trusted local page required");
  const hwnd = win.getNativeWindowHandle().readUInt32LE(0);
  const path = "\\\\.\\pipe\\bcu-widget-" + process.pid + "-" + hwnd;
  const pending = new Map();
  const valid = () => !win.isDestroyed() && !win.isFocused() && !win.isMinimized() &&
    win.isVisible() && win.webContents.getURL() === trustedURL;
  function finish(id, payload) {
    const entry = pending.get(id);
    if (!entry) return;
    pending.delete(id);
    clearTimeout(entry.timer);
    entry.fn(payload);
  }
  function reply(event, id, result) {
    if (!valid() || event.sender !== win.webContents ||
        event.senderFrame !== win.webContents.mainFrame || event.senderFrame.url !== trustedURL) return;
    finish(id, result);
  }
  ipcMain.on("bcu:widget-reply", reply);
  const server = net.createServer(socket => {
    let raw = Buffer.alloc(0), received = false;
    socket.setTimeout(2400, () => socket.destroy());
    socket.on("error", () => socket.destroy());
    socket.on("data", chunk => {
      if (received || raw.length + chunk.length > 3600) return socket.destroy();
      raw = Buffer.concat([raw, chunk]);
      if (raw.at(-1) !== 10) return;
      received = true;
      try {
        const r = JSON.parse(raw.toString("utf8"));
        if (typeof r.token !== "string" || !/^[0-9a-f]{64}$/.test(r.token) ||
            !timingSafeEqual(Buffer.from(r.token), Buffer.from(token)) ||
            !valid() || pending.size !== 0) return socket.destroy();
        const id = randomUUID();
        const timer = setTimeout(() => finish(id, {ok:false}), 1500);
        pending.set(id, { timer, fn: value => {
          if (!socket.destroyed) socket.end(JSON.stringify(value) + "\n");
        }});
        win.webContents.send("bcu:widget", id, r.action, r.params, r.plan, trustedURL);
      } catch { socket.destroy(); }
    });
  });
  server.maxConnections = 3;
  server.on("error", () => { if (server.listening) server.close(); });
  server.listen(path);
  function detach() {
    if (server.listening) server.close();
    ipcMain.removeListener("bcu:widget-reply", reply);
    for (const id of pending.keys()) finish(id, {ok:false});
  }
  win.once("closed", detach);
  win.webContents.once("will-navigate", detach);
  return {server, detach, hwnd};
}
module.exports = { attach };
