const field = key => document.getElementById("ref-" + key);

export function createRefinement(api, toast, reload) {
  let assets = [], selected = "", left = "", right = "", active = false, compare, serial = 0, loaded = "";
  const asset = () => assets.find(a => a.id === selected);
  const version = id => asset()?.versions.find(v => v.id === id);
  function options(key, items, value) {
    field(key).replaceChildren(...items.map(([id,name]) => new Option(name,id)));
    field(key).value = value;
    field(key).disabled = !items.length;
  }
  async function draw(frame = false) {
    const id = ++serial, versions = [version(left),version(right)];
    const key = versions.map(v => v ? v.id + ":" + (v.stamp || v.created) : "").join("/");
    if (loaded === key) { field("approve").disabled = !version(right) || version(right).approved; return; }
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
      if (frame || !loaded) compare.frame();
      loaded = key;
      field("approve").disabled = version(right).approved;
      field("view-status").textContent = "";
    } catch(e) {
      if (id === serial && active) { loaded=""; field("view-status").textContent = "Comparison unavailable · " + e.message; }
    }
  }
  function refresh(list, prefer) {
    const previous = selected;
    assets = list;
    selected = assets.find(a=>a.id===(prefer || selected))?.id || assets[0]?.id || "";
    const versions = asset()?.versions || [];
    if (previous !== selected || !version(right)) right = versions[0]?.id || "";
    if (previous !== selected || !version(left)) left = (versions[1] || versions[0])?.id || "";
    options("asset", assets.map(a=>[a.id,a.name]), selected);
    const rows = versions.map(v=>[v.id,"Version " + v.number + (v.approved ? " · Approved" : "")]);
    field("approve").textContent = version(right)?.approved ? "Candidate approved" : "Approve candidate";
    field("approve").disabled = true;
    for (const [key,id] of [["left",left],["right",right]]) {
      options(key, rows, id);
      const v = version(id);
      field(key+"-info").textContent = v ? v.triangles.toLocaleString()+" triangles · "+(v.bytes/1048576).toFixed(2)+" MiB · "+v.materials+" materials" : "";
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
    leave() {active=false; serial++; loaded=""; compare?.clear();}};
}
