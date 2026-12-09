const $ = (id) => document.getElementById(id);
const field = (key) => $("outfit-" + key);
const slots = ["torso", "legs"];

export function createWorkshop(api, preview, toast) {
  let data, savedId = "", pins = {}, active = false, serial = 0, displayed = "", valid = false;
  let clip = 0, speed = 1;

  function status(text, error = false) {
    field("status").textContent = text;
    field("status").dataset.error = String(error);
  }
  function buttons(ready) {
    valid = ready;
    for (const key of ["save", "export", "parts"]) field(key).disabled = !ready;
  }
  function state() {
    return {character: field("character").value, torso: field("torso").value || null,
      legs: field("legs").value || null, mask: field("mask").checked, clip, speed, pins};
  }
  function request(payload) {
    return {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)};
  }
  function menu(key, entries, first) {
    const select = field(key);
    select.replaceChildren();
    if (first) select.add(new Option(first, ""));
    for (const e of entries) select.add(new Option(e.name, e.id));
  }
  function maskControl(enable) {
    const torso = data.equipment.find(e => e.id === field("torso").value);
    field("build-mask").hidden = !torso || torso.mask;
    field("mask").disabled = !torso?.mask;
    field("mask").checked = Boolean(torso?.mask && enable);
  }
  async function redraw(localSwap = false) {
    const id = ++serial, config = state();
    buttons(false);
    if (!config.character) {
      preview(null);
      status("Add a skinned character to the library to start an outfit.");
      return;
    }
    $("playback").inert = true;
    status("Updating preview…");
    try {
      await preview({workshop: true, localSwap, config, url: "/api/workshop/model", options: request(config),
        preserve: displayed === config.character, clip: config.clip, speed: config.speed, labels: data.clips});
      if (!active || id !== serial) return;
      displayed = config.character;
      status(config.mask ? "Fitted body mask active." : "");
      buttons(true);
    } catch (e) { if (active && id === serial) status(e.message, true); }
    finally { if (active && id === serial) $("playback").inert = false; }
  }
  async function open(character = "", saved = null) {
    active = true;
    buttons(false);
    const id = ++serial;
    try {
      const next = await api("/api/workshop" + (character ? "?character=" + encodeURIComponent(character) : ""));
      if (!active || id !== serial) return;
      data = next;
      savedId = saved?.id || "";
      pins = {...saved?.outfit.pins};
      menu("list", data.saved, "New outfit");
      field("list").value = savedId;
      menu("character", data.characters);
      field("character").value = data.character || "";
      for (const slot of slots) {
        const select = field(slot), entries = data.equipment.filter(e => e.slot === slot);
        menu(slot, entries, "Unequipped");
        const key = saved?.outfit[slot] || "";
        if (key && !entries.some(e => e.id === key)) {
          select.add(new Option("Unavailable saved version", key));
        }
        select.value = key;
      }
      clip = saved?.outfit.clip ?? (data.clips.length ? 0 : -1);
      if (pins.motion && data.motionPins.includes(pins.motion)) clip=data.motionPins.indexOf(pins.motion);
      speed = saved?.outfit.speed ?? 1;
      field("name").value = saved?.name || "";
      maskControl(saved?.outfit.mask);
      if (saved?.outfit.mask && field("mask").disabled) {
        status("The saved body mask is unavailable.", true);
        return;
      }
      await redraw();
    } catch (e) { if (active && id === serial) status(e.message, true); }
  }
  for (const slot of slots) field(slot).onchange = () => {
    delete pins[slot];
    if (slot === "torso") { delete pins.variant; maskControl(true); }
    redraw(true);
  };
  field("build-mask").onclick = async () => {
    const id = serial;
    field("build-mask").disabled = true;
    status("Checking garment coverage across walking and arm poses…");
    try {
      await api("/api/workshop/mask", request(state()));
      if (!active || id !== serial) return;
      data.equipment.find(e=>e.id===field("torso").value).mask=true;
      maskControl(true);
      await redraw();
    } catch(e) { if (active && id===serial) status(e.message,true); }
    finally { field("build-mask").disabled=false; }
  };
  field("mask").onchange = () => redraw(true);
  field("character").onchange = () => open(field("character").value);
  field("list").onchange = () => {
    const s = data.saved.find(o => o.id === field("list").value);
    open(s?.outfit.character || data.character, s);
  };
  $("clips").addEventListener("change", () => {
    if (active) { clip = Number($("clips").value); delete pins.motion; }
  });
  $("speed").addEventListener("change", () => { if (active) speed = Number($("speed").value); });
  field("save").onclick = async () => {
    const name = field("name").value.trim();
    if (!name) { field("name").focus(); status("Give the outfit a name before saving."); return; }
    if (!valid) return;
    const id = serial;
    field("save").disabled = true;
    try {
      const saved = await api("/api/workshop/save", request({id: savedId || null, name, outfit: state()}));
      if (!active || id !== serial) return;
      savedId = saved.id;
      pins = saved.outfit.pins;
      data.saved = [...data.saved.filter(s => s.id !== savedId), saved];
      menu("list", data.saved, "New outfit");
      field("list").value = savedId;
      status("Outfit saved.");
    } catch (e) { status(e.message, true); }
    finally { if (id === serial) field("save").disabled = !valid; }
  };
  async function download(bundle) {
    if (!valid) return;
    try {
      const response = await fetch("/api/workshop/model?bundle=" + bundle, request(state()));
      if (!response.ok) throw Error((await response.json()).detail || "Could not export outfit");
      const url = URL.createObjectURL(await response.blob()), link = document.createElement("a");
      link.href = url;
      link.download = (field("name").value.trim() || "Outfit") + (bundle ? ".zip" : ".glb");
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      toast("Outfit exported");
    } catch (e) { status(e.message, true); }
  }
  field("export").onclick = () => download(false);
  field("parts").onclick = () => download(true);
  function reconcile(assets) {
    if (!active || !data) return;
    const visible = new Set(assets.flatMap(a => a.versions.map(v => v.id)));
    if (!visible.has(data.character) || data.equipment.some(e => !visible.has(e.id))) {
      displayed = "";
      preview(null);
      open(visible.has(data.character) ? data.character : "");
    }
  }
  return {open, reconcile, leave() { active = false; serial++; displayed = ""; $("playback").inert = false; }};
}
