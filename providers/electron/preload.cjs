"use strict";
const {ipcRenderer} = require("electron");
// Only app-defined controls. No CSS selectors, URLs or callback code from the BCU client.
let pending;
const actions = ["widget.invoke","widget.scroll","widget.check","widget.append","widget.select"];
function operation(action,p,plan,trustedURL) {
  if (window !== window.top || location.href !== trustedURL || location.protocol !== "file:" ||
      !actions.includes(action) || document.hasFocus() ||
      typeof p?.widget !== "string" || !/^[A-Za-z][A-Za-z0-9_]{0,47}$/.test(p.widget)) throw Error();
  const matches = [...document.querySelectorAll("[data-bcu]")].filter(x=>x.dataset.bcu===p.widget);
  const el = matches[0];
  if (matches.length !== 1 || el.disabled || el.readOnly || !el.isConnected ||
      el.getClientRects().length === 0 || document.activeElement === el) throw Error();
  let read, want, apply;
  if (action==="widget.append" && el instanceof HTMLTextAreaElement && !el.form &&
      typeof p.text==="string" && p.text.length<=1024 && p.text && !/[\u0000-\u001f]/.test(p.text) &&
      el.selectionStart===el.selectionEnd && el.value.length<=8192) {
    read = () => el.value;
    want = read()+p.text;
    if (el.maxLength>=0 && want.length>el.maxLength) throw Error();
    apply = () => {el.setRangeText(p.text, el.value.length, el.value.length,"end");
      el.dispatchEvent(new Event("input",{bubbles:true}));};
  } else if(action==="widget.check" && el instanceof HTMLInputElement && el.type==="checkbox" &&
      !el.indeterminate && !el.form && typeof p.checked==="boolean") {
    read = () => el.checked; want=p.checked; apply=()=>el.click();
  } else if (action==="widget.invoke" && el instanceof HTMLButtonElement &&
      el.type==="button" && !el.form && el.dataset.bcuCount) {
    const counter = document.getElementById(el.dataset.bcuCount);
    if (!counter || counter.tagName!=="OUTPUT" || !/^[0-9]{1,8}$/.test(counter.textContent)) throw Error();
    read = () => Number(counter.textContent); want=read()+1; apply=()=>el.click();
  } else if(action==="widget.select" && el instanceof HTMLSelectElement && !el.multiple && !el.form &&
      Number.isInteger(p.index) && p.index>=0 && p.index<el.options.length && !el.options[p.index].disabled) {
    read=()=>el.selectedIndex; want=p.index;
    apply=()=>{el.selectedIndex=want;el.dispatchEvent(new Event("change",{bubbles:true}));};
  } else if(action==="widget.scroll" && el.tagName==="DIV" && Number.isInteger(p.lines) &&
      Math.abs(p.lines)<=10 && p.lines!==0 && el.scrollHeight>el.clientHeight) {
    const line = parseFloat(getComputedStyle(el).lineHeight);
    if(!Number.isFinite(line) || line>100) throw Error();
    read=()=>Math.round(el.scrollTop);
    want=Math.round(Math.max(0,Math.min(el.scrollHeight-el.clientHeight,read()+line*p.lines)));
    apply=()=>el.scrollTo({top:want,behavior:"instant"});
  } else throw Error();
  const signature=JSON.stringify([action,p,read(),want,el.options?.[p.index]?.text]);
  if(!plan) {
    const code=crypto.randomUUID().replaceAll("-","");
    pending={code,el,signature,expires:performance.now()+30000};
    setTimeout(()=>{if(pending?.code===code)pending=null;},30000);
    return {ok:true,plan:code};
  }
  const old=pending;pending=null;
  if(!old || old.code!==plan || old.expires<=performance.now() || old.el!==el || old.signature!==signature) throw Error();
  if(read()!==want) apply();
  return {ok:true,verified:el.isConnected && read()===want && !document.hasFocus()};
}
ipcRenderer.on("bcu:widget", (_event,id,...args) => {
  let result;
  try {result=operation(...args);} catch {result={ok:false};}
  ipcRenderer.send("bcu:widget-reply",id,result);
});
