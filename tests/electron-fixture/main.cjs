"use strict";
const {app,BrowserWindow,screen}=require("electron");
const {attach}=require("../../providers/electron/main.cjs");
const {pathToFileURL}=require("node:url");
const path=require("node:path");
const fs=require("node:fs");
const root=process.env.BCU_TEST_DIR;
const token=process.env.BCU_TEST_TOKEN;
if(!root || !token) throw Error();
app.setPath("userData",root);
app.disableHardwareAcceleration();
app.whenReady().then(async()=>{
  const x=Math.min(...screen.getAllDisplays().map(d=>d.bounds.x))-1600;
  const w=new BrowserWindow({show:false,skipTaskbar:true, x,y:0,width:460,height:350,
    webPreferences:{contextIsolation:true,sandbox:true,nodeIntegration:false,
       preload:path.resolve(__dirname,"../../providers/electron/preload.cjs")}});
  w.webContents.setWindowOpenHandler(()=>({action:"deny"}));
  const url=pathToFileURL(path.join(__dirname,"index.html")).href;
  await w.loadURL(url);
  w.showInactive();
  const {server,hwnd}=attach(w,token,url);
  server.once("listening",()=>{
    const file=path.join(root,"ready.tmp");
    fs.writeFileSync(file,JSON.stringify({pid:process.pid,hwnd,version:process.versions.electron}));
    fs.renameSync(file,path.join(root,"ready.json"));
  });
  setInterval(()=>{if(fs.existsSync(path.join(root,"stop")))app.quit();},100);
  setTimeout(()=>app.quit(),45000);
});
