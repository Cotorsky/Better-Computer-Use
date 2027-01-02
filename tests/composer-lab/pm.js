// Standalone application code. It never receives commands from the test process.
import { EditorState, TextSelection } from "prosemirror-state";
import { EditorView } from "prosemirror-view";
import { schema } from "prosemirror-schema-basic";

const codexLayout=document.documentElement.dataset.layout==="codex";
const button=document.getElementById("send");
const busy=button.getAttribute("aria-label")==="Stop";
const seed=document.documentElement.dataset.seed;
const seedDoc=seed?schema.node("doc",null,[
  schema.node("paragraph",null,[
    schema.text("Keep "), schema.text("Bold",seed==="marked"?[schema.marks.strong.create()]:[]),
    schema.text(" here")
  ])
]):undefined;
const initial=EditorState.create({schema,doc:seedDoc,
  selection:seed==="selected"?TextSelection.create(seedDoc,6,10):undefined});
let view;
let changes=0;
let submissions=0;
function update() {
  const {doc, selection}=view.state;
  const marks=[],styled=[];
  doc.descendants((node,pos)=>node.marks.forEach(mark=>{
    marks.push(mark.type.name);
    styled.push([pos,pos+node.nodeSize,mark.type.name]);
  }));
  const state={
    document:doc.textContent, blocks:doc.childCount, marks,styled,
    model:doc.textBetween(0,doc.content.size,"\n","\n"),
    paragraphs:[...view.dom.children].map(e=>e.tagName),
    from:selection.from,to:selection.to,
    transactions:changes,logical_focus:view.hasFocus(),submissions
  };
  const blocked=!busy&&state.model.trim().length===0;
  if(document.documentElement.dataset.transition==="steer")
    button.setAttribute("aria-label",state.model?"Steer":"Stop");
  if(button.disabled!==blocked)button.disabled=blocked;
  state.send_enabled=!busy&&!blocked;
  return state;
}
view = new EditorView({mount:document.getElementById("pm")},{
  state:initial,
  attributes:{id:"pm",class:codexLayout?"":"tiptap",role:"textbox","aria-multiline":"true",
              "aria-label":codexLayout?"Work with Codex":"Composer"},
  dispatchTransaction(transaction) {
    const state = view.state.apply(transaction);
    view.updateState(state);
    ++changes;
    const note=update();
    document.dispatchEvent(new CustomEvent("drafttransaction",{detail:note}));
  }
});
const duplicate=document.getElementById("pm-duplicate");
if(duplicate) {
  new EditorView({mount:duplicate},{
    state:EditorState.create({schema}),
    attributes:{id:"pm-duplicate",role:"textbox","aria-multiline":"true","aria-label":"Work with Codex"}
  });
}
update();
window.sampleModel = update;
if(seed==="selected")document.addEventListener("DOMContentLoaded",()=>{
  if(document.activeElement===view.dom) {
    view.dispatch(view.state.tr.setSelection(TextSelection.create(view.state.doc,6,10)));
  }
});
document.querySelector("form").addEventListener("submit",event=>{
  event.preventDefault();
  if(busy||button.disabled)return;
  ++submissions;
  if(document.documentElement.dataset.transition==="busy")button.setAttribute("aria-label","Stop");
  view.dispatch(view.state.tr.delete(0,view.state.doc.content.size));
});
