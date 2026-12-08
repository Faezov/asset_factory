const field = key => document.getElementById("ref-" + key);

export function createRefinement(api, toast, reload, openForm) {
  let assets = [], selected = "", left = "", right = "", active = false, compare, serial = 0, loaded = "", requested = "";
  let settingsKey, materials = [], defaults = {};
  let framedAsset = "";
  const pending = new Map();
  const asset = () => assets.find(a => a.id === selected);
  const version = id => asset()?.versions.find(v => v.id === id);
  function options(key, items, value) {
    field(key).replaceChildren(...items.map(([id,name]) => new Option(name,id)));
    field(key).value = value;
    field(key).disabled = !items.length;
  }
  async function draw(frame = false) {
    const versions = [version(left),version(right)];
    const key = versions.map(v => v ? v.id + ":" + (v.stamp || v.created) : "").join("/");
    if (requested === key) {
      field("approve").disabled = loaded !== key || !version(right) || version(right).approved;
      return;
    }
    const id = ++serial;
    requested = key; loaded = "";
    field("view-status").textContent = asset() ? "Loading comparison…" : "Add a GLB to the library to compare versions.";
    if (!asset()) { compare?.clear(); loaded = ""; return; }
    try {
      if (!compare) {
        const {createComparison} = await import("./compare.js");
        if (id !== serial || !active) return;
        compare = createComparison(field("stage"));
      }
      await Promise.all(versions.map((v,i) => compare.load(i,v)));
      if (id !== serial || !active) return;
      if (frame || framedAsset !== selected) { compare.frame(); framedAsset=selected; }
      loaded = key;
      field("approve").disabled = version(right).approved;
      field("view-status").textContent = "";
    } catch(e) {
      if (id === serial && active) { requested=loaded=""; field("view-status").textContent = "Comparison unavailable · " + e.message; }
    }
  }
  const post = (url, data) => api(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
  const controls = {
    triangles:["Triangle budget",1000,1000000,1], steps:["Sampling steps",1,64,1],
    seed:["Seed",0,4294967295,1], clearance:["Clearance (m)",.0001,.08,"any"]
  };
  function showRecipe(recipe) {
    const container = field("recipe-fields");
    container.replaceChildren();
    for (const [key,value] of Object.entries(recipe || {})) {
      const [name,min,max,step] = controls[key];
      const label = document.createElement("label"), input = document.createElement("input");
      label.className = "field";
      label.textContent = name;
      Object.assign(input,{type:"number",name:key,min,max,step,value,required:true});
      label.append(input); container.append(label);
    }
    const canBuild = ["Props","Equipment","Characters"].includes(asset()?.category);
    field("new-inputs").hidden = !canBuild;
    field("regenerate").hidden = !recipe;
    field("recipe-info").textContent = recipe ? "Reuse saved generation inputs." : !asset() ? "" :
      canBuild ? "Choose inputs to generate another version of this asset." : "No Studio generator is available for this asset category.";
  }
  field("new-inputs").onclick = () => openForm(asset(),version(right));
  field("regenerate").onclick = async () => {
    const values = {};
    for (const input of field("recipe-fields").querySelectorAll("input")) {
      if (!input.reportValidity()) return;
      values[input.name] = input.valueAsNumber;
    }
    field("regenerate").disabled = true;
    try { await enqueue("regenerate",values); }
    catch(e) { field("status").textContent=e.message; }
    finally { field("regenerate").disabled=false; }
  };
  function factors() {
    const mat = materials[Number(field("material").value)];
    if (!mat) return;
    const color = mat.baseColorFactor.slice(0,3).map(v => {
      const srgb = v <= .0031308 ? 12.92*v : 1.055*Math.pow(v,1/2.4)-.055;
      return Math.round(255*Math.min(1,Math.max(0,srgb))).toString(16).padStart(2,"0");
    }).join("");
    defaults = {color:"#"+color,roughness:String(mat.roughnessFactor),metallic:String(mat.metallicFactor)};
    for (const [key,value] of Object.entries(defaults)) field(key).value=value;
    field("apply").disabled=true;
  }
  async function settings(v) {
    const key=v ? v.id+":"+v.stamp : "";
    if (settingsKey===key) return;
    field("triangles").max = Math.max(1,(v?.triangles || 0)-1);
    field("triangles").value = v ? Math.max(1,Math.floor(v.triangles/2)) : "";
    field("optimize").disabled = !v || v.triangles<2;
    settingsKey=key; materials=[]; options("material",[],""); field("apply").disabled=true; showRecipe(null);
    field("mask-note").hidden=true;
    if (!v) return;
    try {
      const data=await api("/api/refinement/"+v.id+"/settings");
      if (settingsKey!==key) return;
      materials=data.materials; showRecipe(data.recipe); field("mask-note").hidden=!data.has_mask;
      options("material",materials.map((m,i)=>[i,m.name]),"0"); factors();
    } catch(e) {if(settingsKey===key) field("status").textContent=e.message;}
  }
  async function enqueue(operation, values) {
    const v=version(right), assetId=selected;
    if (!v) return;
    const job=await post("/api/refinement/"+v.id+"/"+operation,{stamp:v.stamp,...values});
    pending.set(assetId,{job:job.id, source:v.id});
    if (selected===assetId) field("status").textContent="Queued a new version. Progress is available in Job queue.";
  }
  field("optimize").onclick=async()=>{
    if (!field("triangles").reportValidity()) return;
    field("optimize").disabled=true;
    try { await enqueue("geometry",{triangles:Number(field("triangles").value)}); }
    catch(e) { field("status").textContent=e.message; }
    finally { field("optimize").disabled=!version(right) || version(right).triangles<2; }
  };
  field("material").onchange=factors;
  for(const key of ["color","roughness","metallic"]) field(key).oninput=()=>{
    field("apply").disabled=!materials.length || !Object.keys(defaults).some(k=>field(k).value!==defaults[k]);
  };
  field("apply").onclick=async()=>{
    const values={material:Number(field("material").value)};
    for(const k of Object.keys(defaults)) if(field(k).value!==defaults[k]) {
      if (!field(k).checkValidity() || !field(k).value) { field(k).reportValidity(); return; }
      values[k]=k==="color" ? field(k).value : Number(field(k).value);
    }
    field("apply").disabled=true;
    try { await enqueue("material",values); }
    catch(e){field("status").textContent=e.message;field("apply").disabled=false;}
  };
  function refresh(list, prefer) {
    const previous = selected;
    assets = list;
    selected = assets.find(a=>a.id===(prefer || selected))?.id || assets[0]?.id || "";
    const versions = asset()?.versions || [];
    if (previous !== selected || !version(right)) right = versions[0]?.id || "";
    if (previous !== selected || !version(left)) left = (versions[1] || versions[0])?.id || "";
    options("asset", assets.map(a=>[a.id,a.name]), selected);
    if (previous!==selected) field("status").textContent="";
    const queued=pending.get(selected);
    if (queued && version(queued.job)) {
      left=version(queued.source)?.id || left; right=queued.job; pending.delete(selected);
      field("status").textContent="New version ready for comparison.";
    }
    settings(version(right));
    const rows = versions.map(v=>[v.id,"Version " + v.number + (v.approved ? " · Approved" : "")]);
    field("approve").textContent = version(right)?.approved ? "Candidate approved" : "Approve candidate";
    field("approve").disabled = true;
    for (const [key,id] of [["left",left],["right",right]]) {
      options(key, rows, id);
      const v = version(id);
      field(key+"-info").textContent = v ? v.triangles.toLocaleString()+" triangles · "+(v.bytes/1048576).toFixed(2)+" MiB · "+v.materials+(v.materials===1 ? " material" : " materials") : "";
    }
    draw(previous !== selected);
  }
  field("approve").onclick = async () => {
    const v = version(right);
    if (!v) return;
    field("approve").disabled = true;
    try {
      await api("/api/refinement/"+v.id+"/approve", {method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({stamp:v.stamp})});
      await reload(); toast("Version " + v.number + " approved");
    } catch (e) { field("status").textContent=e.message; field("approve").disabled=false; }
  };
  field("asset").onchange = () => refresh(assets,field("asset").value);
  field("left").onchange = () => {left=field("left").value; refresh(assets);};
  field("right").onchange = () => {right=field("right").value; refresh(assets);};
  field("frame").onclick = () => compare?.frame();
  return {open(list, prefer) {active=true; refresh(list,prefer);}, refresh,
    jobs(list) {
      const queued=pending.get(selected);
      const job=queued && list.find(j=>j.id===queued.job);
      if (job && ["failed","interrupted"].includes(job.state)) {
        field("status").textContent=job.error || job.stage; pending.delete(selected);
      }
    },
    leave() {active=false; serial++; requested=loaded=framedAsset=""; compare?.clear();}};
}
