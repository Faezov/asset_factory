const el = key => document.getElementById("anim-" + key);
const clipSelect = () => document.getElementById("clips");
const json = data => ({method:"POST", headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});

export function createAnimations(api, preview, setRange) {
  let active=false, ticket=0, characters=[], tracks=[], chosen="", selected=new Set(), busy=false;
  const status = message => { el("status").textContent=message; };
  function buttons() {
    el("export").disabled=busy || !selected.size;
    el("submit").disabled=busy || !el("character").value;
    el("editor").disabled=busy || !chosen;
  }
  function showClip(id) {
    const track=tracks.find(t=>t.id===id);
    chosen=track?.id || "";
    if (track) {
      el("name").value=track.name+" edit";
      el("start").value="0";
      el("end").value=String(Number(track.duration.toFixed(6)));
      el("loop").checked=track.loop;
    }
    el("archive").hidden=track?.kind!=="Library";
    for (const btn of el("tracks").querySelectorAll("button")) btn.setAttribute("aria-current",String(btn.dataset.clip===chosen));
    buttons();
  }
  function endTime() {
    const duration=tracks.find(t=>t.id===chosen)?.duration;
    const end=el("end").valueAsNumber;
    return duration!==undefined && end===Number(duration.toFixed(6)) ? duration : end;
  }
  function showRange() {
    const start=el("start").valueAsNumber, end=endTime();
    const valid=setRange(start,end,el("loop").checked);
    el("save").disabled=!valid;
    status(valid ? "" : "Choose an in point before the out point, within the clip duration.");
  }
  for (const key of ["start","end","loop"]) el(key).oninput=showRange;
  clipSelect().addEventListener("change",()=>{
    if (active) { showClip(tracks[Number(clipSelect().value)]?.id); el("save").disabled=false; status(""); }
  });
  function rows() {
    el("tracks").replaceChildren();
    for (const [i,t] of tracks.entries()) {
      const row=document.createElement("div"), box=document.createElement("input"), button=document.createElement("button");
      row.className="anim-track";
      box.type="checkbox"; box.checked=selected.has(t.id); box.setAttribute("aria-label","Export "+t.name);
      box.onchange=()=>{ if (box.checked) selected.add(t.id); else selected.delete(t.id); buttons(); };
      button.textContent=t.name; button.dataset.clip=t.id;
      const info=document.createElement("small"); info.textContent=t.kind+" · "+t.duration.toFixed(2)+" s";
      button.append(info);
      button.onclick=()=>{ clipSelect().value=String(i); clipSelect().dispatchEvent(new Event("change")); };
      row.append(box,button); el("tracks").append(row);
    }
  }
  function sourceFields() {
    const upload=!el("source").value;
    el("file-field").hidden=!upload;
    el("file").required=upload;
    el("index-field").hidden=!upload || !el("file").files[0]?.name.toLowerCase().endsWith(".glb");
  }
  function inputName() {
    sourceFields();
    const name=el("source").value || el("file").files[0]?.name;
    if (name) el("import-name").value=name.replace(/\.[^.]+$/,"").replace(/[_-]/g," ");
  }
  el("source").onchange=inputName; el("file").onchange=inputName;
  async function refresh(prefer="", reset=false) {
    const seq=++ticket, char=el("character").value;
    busy=true; chosen=""; buttons();
    if (!char) {
      preview(null); tracks=[]; selected.clear(); rows(); showClip(""); busy=false; buttons();
      status("Add a skinned character to the asset library."); return;
    }
    status("Loading motion library…");
    try {
      const data=await api("/api/animations?character_id="+encodeURIComponent(char));
      if (!active || seq!==ticket) return;
      tracks=data.clips;
      selected=reset ? new Set(tracks.map(t=>t.id)) : new Set(tracks.filter(t=>selected.has(t.id) || t.id===prefer).map(t=>t.id));
      const currentSource=el("source").value;
      el("source").replaceChildren(new Option("Upload a file",""),...data.sources.map(n=>new Option(n,n)));
      if (data.sources.includes(currentSource)) el("source").value=currentSource;
      sourceFields();
      rows();
      el("archive-list").hidden=!data.archived.length;
      el("archived").replaceChildren(...data.archived.map(t=>{
        const btn=document.createElement("button"); btn.className="secondary"; btn.textContent="Restore "+t.name;
        btn.onclick=()=>change(async()=>{await api("/api/animations/"+t.id+"/archive?restore=true",{method:"POST"});return t.id;});
        return btn;
      }));
      const index=Math.max(0,tracks.findIndex(t=>t.id===prefer));
      if (tracks.length) {
        await preview({animation:true, url:"/api/animations/model", options:json({character:char,clips:tracks.map(t=>t.id)}),
                       clip:index,labels:tracks.map(t=>t.name)});
      } else await preview({id:char,animation:true});
      if (!active || seq!==ticket) return;
      showClip(tracks[index]?.id); el("save").disabled=false; status("");
    } catch(e) { if (active && seq===ticket) {preview(null); selected.clear(); tracks=[]; rows(); showClip(""); status(e.message);} }
    finally { if (active && seq===ticket) {busy=false;buttons();} }
  }
  async function change(operation,message) {
    if (busy) return;
    const seq=ticket;
    busy=true; buttons(); status(message || "Updating library…");
    try {
      const id=await operation();
      if (active && seq===ticket) await refresh(id);
    } catch(e) { if(active && seq===ticket) status(e.message); }
    finally { if(active && seq===ticket) {busy=false;buttons();} }
  }
  el("save").onclick=()=>change(async()=>{
    const r=await api("/api/animations/edit",json({character:el("character").value,clip:chosen,name:el("name").value,
      start:el("start").valueAsNumber,end:endTime(),loop:el("loop").checked}));return r.id;
  });
  el("archive").onclick=()=>change(async()=>{await api("/api/animations/"+chosen+"/archive",{method:"POST"});});
  el("import").onsubmit=e=>{
    e.preventDefault();
    change(async()=>{
      const form=new FormData();
      form.set("character_id",el("character").value); form.set("name",el("import-name").value);
      if (el("source").value) form.set("workspace_fbx",el("source").value);
      else {form.set("file",el("file").files[0]);if(!el("index-field").hidden)form.set("source_index",el("index").value);}
      const r=await api("/api/animations/import",{method:"POST",body:form});
      return r.id;
    },"Importing motion onto this skeleton…");
  };
  el("export").onclick=async()=>{
    const seq=ticket;
    busy=true; buttons(); status("Exporting character…");
    try {
      const r=await fetch("/api/animations/model",json({character:el("character").value,clips:tracks.filter(t=>selected.has(t.id)).map(t=>t.id)}));
      if (!r.ok) throw Error((await r.json()).detail || "Export failed");
      const url=URL.createObjectURL(await r.blob()), link=document.createElement("a");
      link.href=url; link.download="character-animations.glb"; link.click(); setTimeout(()=>URL.revokeObjectURL(url),10000);
      if (active && seq===ticket) status("Character exported with "+selected.size+" clips.");
    } catch(e) { if (active && seq===ticket) status(e.message); }
    finally { if (active && seq===ticket) {busy=false;buttons();} }
  };
  el("character").onchange=()=>refresh("",true);
  function open(assets) {
    active=true;
    const prior=el("character").value;
    characters=assets.filter(a=>a.category==="Characters").flatMap(a=>a.versions.filter(v=>v.skins===1)
      .map(v=>({id:v.id,label:a.name+" · v"+v.number})));
    el("character").replaceChildren(...characters.map(c=>new Option(c.label,c.id)));
    if (characters.some(c=>c.id===prior)) el("character").value=prior;
    return refresh("",true);
  }
  return {open, leave(){active=false;ticket++;},reconcile(assets){
    if (!active) return;
    const available=assets.filter(a=>a.category==="Characters").flatMap(a=>a.versions.filter(v=>v.skins===1).map(v=>v.id));
    if (available.join()!==characters.map(c=>c.id).join()) open(assets);
  }};
}
