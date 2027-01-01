document.querySelector("button").addEventListener("click",()=>{
 const value=document.querySelector("output");
 value.textContent=String(Number(value.textContent)+1);
});
document.querySelector("div").textContent="sample\n".repeat(50);
