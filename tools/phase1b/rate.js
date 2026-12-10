"use strict";
const $ = id => document.getElementById(id);
const key = "mmt-1b-v1-" + batch.id;
const empty = () => ({version:1, batch:batch.id, index:0, rows:{}});
let state = JSON.parse(localStorage.getItem(key) || "null") || empty();
let active = false, last = 0;
const item = () => batch.items[state.index];
const row = () => state.rows[item().id];
const axes = {meaning:"Sai nghĩa", omission:"Thiếu ý", addition:"Thêm ý", speaker:"Sai người nói",
  addressee:"Sai người nghe", wrong_hierarchy:"Sai vai vế", intra_scene_drift:"Xưng hô thiếu nhất quán",
  directional_mismatch:"Sai chiều xưng hô", glossary:"Tên / thuật ngữ trong glossary",
  terminology:"Tên / thuật ngữ ngoài glossary", continuity:"Mất ngữ cảnh liên trang",
  propagation:"Lặp lỗi bản dịch trước", naturalness:"Thiếu tự nhiên"};
function save() {
  try { localStorage.setItem(key, JSON.stringify(state)); }
  catch { active=false; $("message").textContent="Lưu tại máy thất bại. Xuất tiến độ JSON trước khi đóng."; }
}
function ensureRow() {
  if (!row()) state.rows[item().id]={stage:"edit", final:item()[item().first], errors:{A:[],B:[]}, terms:[],
    semantic_ms:0, overhead_ms:0, excluded_gaps:0, speaker:"",addressee:"",visual:"",winner:"",note:""};
  return row();
}
function tick() {
  if (!active) return;
  const now=Date.now(), delta=now-last;
  if (delta>300000 || delta<0) { row().excluded_gaps++; active=false; }
  else row()[row().stage==="edit"?"semantic_ms":"overhead_ms"]+=delta;
  last=now; save();
}
function pause() { tick(); active=false; }
function timing() {
  const r=row();
  $("clock").textContent=active?"Tạm dừng":"Bắt đầu / tiếp tục";
  $("elapsed").textContent="Sửa nghĩa "+Math.floor(((r?.semantic_ms||0)+(active&&r.stage==="edit"?Date.now()-last:0))/1000)+" s · Chấm "+Math.floor(((r?.overhead_ms||0)+(active&&r.stage==="compare"?Date.now()-last:0))/1000)+" s";
}
function toggle() {
  if (active) pause();
  else if(row()?.stage!=="done"){ensureRow();active=true;last=Date.now();save();}
  render();
}
function menu(options, value, change) {
  const select=document.createElement("select");
  for(const [k,v] of Object.entries(options)) select.add(new Option(v,k));
  select.value=value; select.required=true; select.onchange=()=>{change(select.value);save();};
  return select;
}
function arms() {
  const target=$("arms"); target.replaceChildren();
  for(const arm of ["A","B"]) {
    const box=document.createElement("fieldset"), legend=document.createElement("legend");
    legend.textContent="Phương án "+arm; box.append(legend);
    const p=document.createElement("p");p.textContent=item()[arm];box.append(p);
    for(const [i,e] of row().errors[arm].entries()) {
      const line=document.createElement("div");
      line.append(menu({"":"Loại lỗi",...axes},e.axis,v=>e.axis=v),
        menu({"":"Mức lỗi",Minor:"Minor",Major:"Major",Critical:"Critical"},e.severity,v=>e.severity=v),
        menu({"":"Nguyên nhân",OCR_root:"OCR",Translation_root:"Dịch"},e.root,v=>e.root=v));
      const del=document.createElement("button");del.type="button";del.textContent="Xóa lỗi";
      del.onclick=()=>{row().errors[arm].splice(i,1);save();render();};line.append(del);box.append(line);
    }
    const add=document.createElement("button");add.type="button";add.textContent="+ Ghi lỗi";
    add.onclick=()=>{row().errors[arm].push({axis:"",severity:"",root:""});save();render();};box.append(add);target.append(box);
  }
}
function termFields() {
  const container=$("terms");container.replaceChildren();
  for(const [index,term] of row().terms.entries()){
    const line=document.createElement("div");
    for(const [key,label] of [["jp","Khái niệm JP"],["A","Cách dịch A"],["B","Cách dịch B"]]){
      const input=document.createElement("input");input.placeholder=label;input.setAttribute("aria-label",label);
      input.value=term[key];input.required=true;
      input.oninput=()=>{term[key]=input.value;tick();};line.append(input);
    }
    line.append(menu({"":"Phạm vi",glossary:"Trong glossary",chapter:"Ngoài glossary"},term.scope,v=>term.scope=v));
    for(const side of ["A","B"]){
      line.append(menu({"":"Đánh giá "+side,ok:side+" đúng",error:side+" lệch"},term[side+"_use"],v=>term[side+"_use"]=v));
    }
    const del=document.createElement("button");del.type="button";del.textContent="Xóa lượt";
    del.onclick=()=>{row().terms.splice(index,1);save();render();};line.append(del);container.append(line);
  }
}
$("addTerm").onclick=()=>{row().terms.push({jp:"",A:"",B:"",scope:"",A_use:"",B_use:""});save();render();};
function render() {
  const q=item(),r=row(),stage=r?.stage||"edit";
  $("title").textContent=q.id+" · "+(state.index+1)+"/"+batch.items.length;
  $("progress").textContent=Object.values(state.rows).filter(r=>r.stage==="done").length+" phiếu đã chốt";
  $("jp").textContent=q.jp;$("crop").src=$("cropLink").href=q.crop;$("page").src=$("pageLink").href=q.image;
  $("context").replaceChildren(...q.context.map(n=>{const p=document.createElement("p"),a=document.createElement("a");
    a.href=n.image;a.target="_blank";a.textContent=n.before?"Trước":"Sau";p.append(a," · "+n.jp);return p;}));
  document.querySelector("aside").hidden=!active && stage!=="done";
  $("semantic").hidden=stage!=="edit";$("rubric").hidden=stage==="edit";
  $("mode").textContent=stage==="edit"?"Bấm bắt đầu, đọc nguồn và sửa một phương án.":stage==="done"?"Đã xác nhận.":"Đối chiếu hai phương án. Ghi từng lỗi, để trống danh sách nếu đúng.";
  $("initial").textContent=active?q[q.first]:"";$("finalText").value=active?(r?.final||""):"";
  $("finalText").disabled=$("lock").disabled=!active;
  if(stage!=="edit"){
    arms();termFields();$("policy").textContent=q.policy;
    for(const f of ["speaker","addressee","visual","winner","note"]) $(f).value=r[f];
    for(const el of $("rubric").elements) el.disabled=!active||stage==="done";
  }
  $("clock").disabled=stage==="done";timing();
}
$("clock").onclick=toggle;
$("lock").onclick=()=>{if(!$("finalText").value.trim()){alert("Cần bản sửa cuối cùng.");return;}
  if(!confirm("Chốt bản sửa trước khi xem cả hai phương án?"))return;
  tick();row().stage="compare";save();render();};
$("rubric").onsubmit=e=>{e.preventDefault();
  if(item().A===item().B && row().winner!=="Ngang nhau"){alert("Hai bản giống nhau. Kiểm tra lại lựa chọn.");return;}
  if(item().A===item().B){
    const codes=side=>row().errors[side].map(e=>[e.axis,e.severity,e.root].join("/")).sort().join("|");
    if(codes("A")!==codes("B")){alert("Hai bản giống nhau cần cùng nhãn lỗi.");return;}
  }
  if(!confirm("Xác nhận các nhãn và bản sửa cuối cùng?"))return;
  pause();row().stage="done";save();move(1);};
for(const f of ["finalText","speaker","addressee","visual","winner","note"]) $(f).oninput=()=>{
  if(active){row()[f==="finalText"?"final":f]=$(f).value;tick();}};
function move(by){pause();state.index=Math.max(0,Math.min(batch.items.length-1,state.index+by));save();render();}
$("prev").onclick=()=>move(-1);$("next").onclick=()=>move(1);
document.onkeydown=e=>{if(!e.altKey || e.repeat || $("viewer").open)return;
  if(["ArrowLeft","ArrowRight","Space"].includes(e.code)){e.preventDefault();
    if(e.code==="Space")toggle();else move(e.code==="ArrowLeft"?-1:1);}};
document.addEventListener("visibilitychange",()=>{if(document.hidden){pause();render();}});
window.addEventListener("pagehide",pause);
for (const event of ["keydown","pointerdown","wheel"]) {
  document.addEventListener(event,()=>{if(active) tick();},{capture:true,passive:true});
}
document.querySelector("aside").addEventListener("click",event=>{
  const link=event.target.closest("a");
  if(!link)return;
  event.preventDefault();$("largeImage").src=link.href;$("viewer").showModal();
});
$("closeImage").onclick=()=>$("viewer").close();
setInterval(()=>{
  if(active && Date.now()-last>300000){tick();render();}
  else timing();
},1000);
$("backup").onclick=()=>{tick();const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([JSON.stringify(state,null,2)],{type:"application/json"}));
  a.download="phase1b-progress.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);};
$("restore").onchange=async e=>{
  try {const s=JSON.parse(await e.target.files[0].text());
    if(s.batch!==batch.id||s.version!==1||!Number.isInteger(s.index)||!batch.items[s.index]||!s.rows||
      Object.entries(s.rows).some(([id,r])=>!batch.items.some(q=>q.id===id)||!["edit","compare","done"].includes(r.stage)||
      !Array.isArray(r.terms)||!Array.isArray(r.errors?.A)||!Array.isArray(r.errors?.B)))throw Error();
    if(confirm("Thay tiến độ trong trình duyệt bằng bản sao đã chọn?")){pause();state=s;save();render();}
  } catch {alert("Tệp không hợp lệ hoặc khác gói chấm.");} e.target.value="";
};
render();
