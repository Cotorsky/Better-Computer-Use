"use strict";
const target=document.documentElement.dataset.initialFocus;
const editors=[...document.querySelectorAll("input,textarea,[contenteditable]")];
const read = e => e.isContentEditable ? e.innerText : e.value;
const key = el => el && el.id || "none";
const model = new Map(editors.map(e => [e,read(e)]));
function report(type,editor,event=null) {
  const e = editor || document.getElementById("pm");
  const sel=window.getSelection();
  const nodes=[...e.children].map(n=>n.tagName);
  const msg={type,id:key(e),focus:key(document.activeElement),active:document.hasFocus(),
    inputType:event?.inputType||"",trusted:event?.isTrusted||false,
    dom:read(e),model:model.get(e),children:nodes,range:sel?.rangeCount,
    text:e.textContent,composition:Boolean(event?.isComposing)};
  if(e.id==="pm")Object.assign(msg,window.sampleModel());
  console.log("LAB:"+JSON.stringify(msg));
}
for(const e of editors) {
  for(const name of ["beforeinput","input","change","focusin","focusout","keydown","paste","compositionstart"]) {
    e.addEventListener(name,evt=>{
      if(name==="input")model.set(e,read(e));
      report(name,e,evt);
    });
  }
  if(e.isContentEditable)new MutationObserver(()=>report("mutation",e)).observe(e,
    {attributes:true,characterData:true,childList:true,subtree:true});
}
document.querySelector("form").addEventListener("submit",e => {e.preventDefault();report("submit",null,e)});
document.addEventListener("drafttransaction",()=>report("transaction",null));
if(target!=="none"){
  // The fixture selects its initial logical editor before its window is shown.
  // The OS window always starts hidden on the private, non-input desktop.
  document.getElementById(target).focus({preventScroll:true});
}
report("initial",null);
for(const e of editors)report("seed",e);
setInterval(()=>{for(const e of editors)report("sample",e)},180);
