import { createRefinement } from "./refinement.js";
import { createAnimations } from "./animations.js";
import { createWorkshop } from "./workshop.js";
const $ = (id) => document.getElementById(id);
const paths = {
  library:
    '<rect x="3" y="3" width="7" height="7" rx="1.4"/><rect x="14" y="3" width="7" height="7" rx="1.4"/><rect x="3" y="14" width="7" height="7" rx="1.4"/><rect x="14" y="14" width="7" height="7" rx="1.4"/>',
  queue: '<rect x="3" y="4" width="18" height="6" rx="1.5"/><path d="M5 14h14M7 18h10"/>',
  cube: '<path d="m12 2 9 5v10l-9 5-9-5V7zm0 10 9-5M3 7l9 5v10"/>',
  person: '<circle cx="12" cy="7" r="3.7"/><path d="M4.5 21v-2.3a7.5 7.5 0 0 1 15 0V21"/>',
  equip: '<path d="m12 3 8 3v6c0 4-4 7-8 9-4-2-8-5-8-9V6z"/>',
  tree: '<path d="m12 2 5 7h-2l4 6h-3l3 4H5l3-4H5l4-6H7zM12 19v3"/>',
  drive: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 14h18M7 16.5h.1M10 16.5h.1"/>',
  workspace: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 4v16"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  grid: '<path d="m12 4 10 6-10 7L2 10zm-5 3 10 7m0-7L7 14"/>',
  wire: '<path d="m12 2 9 6-3 12H6L3 8zm0 0L6 20 21 8H3l15 12z"/>',
  focus: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/><circle cx="12" cy="12" r="2"/>',
  expand: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5m0-13 5-5M8 16l-5 5"/>',
  orbit:
    '<ellipse cx="12" cy="12" rx="10" ry="4.5" transform="rotate(-29 12 12)"/><circle cx="12" cy="12" r="2"/>',
  search: '<circle cx="10" cy="10" r="6.5"/><path d="m15 15 6 6"/>',
  refresh: '<path d="M20 8a8 8 0 1 0 1 7M20 3v5h-5"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
  upload: '<path d="M12 16V4m-5 5 5-5 5 5M4 16v4h16v-4"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  trash: '<path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/>',
  play: '<path d="m7 4 13 8-13 8z"/>',
  pause: '<path d="M8 4v16m8-16v16"/>',
  history: '<path d="M4 5v5h5M4 10a8 8 0 1 1 .6 6M12 7v5l3 2"/>',
  arrow: '<path d="m9 6 6 6-6 6"/>',
};
const icon = (n) =>
  '<i aria-hidden="true"><svg viewBox="0 0 24 24">' + (paths[n] || paths.cube) + "</svg></i>";
window.icon = icon;
document.querySelectorAll("[data-icon]").forEach((i) => (i.outerHTML = icon(i.dataset.icon)));
const categories = { Props: "cube", Characters: "person", Equipment: "equip", Environments: "tree" };
const buildKinds = { Props: "prop", Characters: "character", Equipment: "equipment" };
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const fmt = (n) => Number(n).toLocaleString(),
  short = (n) =>
    n >= 1000000 ? (n / 1e6).toFixed(1) + "M" : n >= 1000 ? (n / 1000).toFixed(n < 10000 ? 1 : 0) + "k" : n;
let assets = [],
  removed = [],
  motions = [],
  jobs = [],
  current,
  version,
  page = "library",
  category = "",
  selectedJob = "",
  offset = 0,
  log = "",
  target = "",
  viewer = null,
  workshop,
  animation,
  refinement,
  previewId,
  libraryKey = "",
  jobKey = "",
  toastTimer;
const preferred = a => a?.versions.find(v => v.approved) || a?.versions[0];
const vOf = (a) => a?.versions.find((v) => v.id === version) || preferred(a);
const asset = () => assets.find((a) => a.id === current);
function toast(t) {
  $("toast").textContent = t;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").hidden = true), 3500);
}
async function api(url, options) {
  const r = await fetch(url, options);
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    throw Error(typeof e.detail === "string" ? e.detail : r.statusText);
  }
  return r.json();
}
function switchPage(next) {
  if (page === "workshop" && next !== page) {
    workshop.leave();
    previewId = undefined;
    viewer?.(null);
  }
  if (page === "animation" && next !== page) { animation.leave(); previewId=undefined; viewer?.(null); }
  if (page === "refinement" && next !== page) refinement.leave();
  page = next;
  const assembling = page === "workshop", animating = page === "animation";
  document.body.classList.toggle("workshop", assembling || animating);
  $("library-inspector").hidden = assembling || animating;
  $("animation-inspector").hidden = !animating;
  $("animation-library").hidden = !animating;
  $("workshop-inspector").hidden = !assembling;
  $("refinement-page").hidden = page !== "refinement";
  $("create").hidden = assembling || animating || page === "refinement";
  if (page === "refinement") refinement.open(assets, current);
  $("view-label").textContent = assembling ? "Outfit preview" : "Model preview";
  if (assembling) workshop.open();
  if (animating) { $("view-label").textContent="Animation preview"; animation.open(assets); }
  $("library-page").hidden = page !== "library" && !assembling && !animating;
  $("jobs-page").hidden = page !== "jobs";
  $("removed-page").hidden = page !== "removed";
  $("heading").textContent = { library: "Asset library", jobs: "Job queue", removed: "Removed assets", workshop: "Character Workshop", animation: "Animation Workshop", refinement: "Asset refinement" }[page];
  $("crumb").textContent = $("heading").textContent;
  document
    .querySelectorAll(".nav")
    .forEach((b) => b.classList.toggle("active", b.dataset.page === page && !category));
  subtitle();
  if (page === "jobs") renderJobs();
  if (page === "removed") renderRemoved();
}
function subtitle() {
  const count = jobs.filter((j) => j.state === "queued" || j.state === "running").length;
  $("subtitle").textContent =
    page === "animation" ? "Preview, edit and export motion clips for a character." : page === "refinement" ? "Compare versions with linked orbit, pan and zoom." : page === "workshop" ? "Equip a character, preview its movement and save an outfit." : page === "library"
      ? fmt(assets.length) + " assets in your local workspace"
      : page === "removed"
        ? "Restore assets to the library or delete their GLBs from disk."
        : count
          ? count + " active or waiting · One GPU worker"
          : jobs.length + " jobs in this workspace";
  $("job-count").textContent = count || "";
}
function ordered() {
  let entries = assets.filter(
    (a) =>
      (!category || a.category === category) &&
      (a.name + " " + a.category + " " + a.versions[0].path)
        .toLowerCase()
        .includes($("search").value.toLowerCase()),
  );
  if ($("sort").value === "date")
    return entries.sort((a, b) => b.versions[0].created - a.versions[0].created);
  if ($("sort").value === "name") return entries.sort((a, b) => a.name.localeCompare(b.name));
  const groups = Object.keys(categories).map((c) =>
    entries
      .filter((a) => a.category === c)
      .sort((a, b) => {
        const rank = (x) =>
          x.versions[0].source_job ? 4 : /^(characters|equipment)\//.test(x.versions[0].path) ? 3 : 1;
        return rank(b) - rank(a) || a.name.localeCompare(b.name);
      }),
  );
  const items = [];
  for (let i = 0; i < Math.max(0, ...groups.map((g) => g.length)); i++)
    groups.forEach((g) => {
      if (g[i]) items.push(g[i]);
    });
  return items;
}
function renderCards() {
  const list = ordered();
  $("collection-title").textContent = category || "All assets";
  $("asset-count").textContent = list.length;
  $("empty").hidden = !!list.length;
  $("empty").textContent = assets.length
    ? "No matching assets."
    : "Generate your first prop or add a GLB to the workspace.";
  $("cards").innerHTML = list
    .map((a) => {
      const v = preferred(a);
      return (
        '<div class="asset-tile"><button class="card ' +
        (a.id === current ? "selected" : "") +
        '" data-id="' +
        a.id +
        '" aria-label="Preview ' +
        esc(a.name) +
        '"><div class="thumb">' +
        (v.thumbnail
          ? '<img loading="lazy" src="' + v.thumbnail + '" alt="">'
          : '<span class="pending">' + icon(categories[a.category]) + "</span>") +
        '</div><div class="card-info"><span class="card-title">' +
        esc(a.name) +
        '</span><span class="card-meta"><span>' +
        esc(a.category) +
        "</span><span>" +
        short(v.triangles) +
        ' tris</span></span></div></button><button class="card-remove" data-remove="' +
        esc(a.id) + '" aria-label="Remove ' + esc(a.name) + ' from library" aria-haspopup="dialog">' +
        icon("trash") + 'Remove</button></div>'
      );
    })
    .join("");
}
function renderInspector() {
  if (page === "workshop" || page === "animation") return;
  const a = asset(),
    v = vOf(a);
  if (!a) {
    $("inspect").textContent = "Select an asset.";
    if (previewId !== null) {
      viewer?.(null);
      previewId = null;
    }
    return;
  }
  $("inspect").innerHTML =
    "<h2>" +
    esc(a.name) +
    '</h2><span class="kind">' +
    icon(categories[a.category]) +
    esc(a.category) +
    '</span><dl class="data">' +
    [
      ["Triangles", fmt(v.triangles)],
      ["Meshes", v.meshes],
      ["Materials", v.materials],
      ["File size", (v.bytes / 1048576).toFixed(1) + " MB"],
    ]
      .map(([k, n]) => "<div><dt>" + k + "</dt><dd>" + n + "</dd></div>")
      .join("") +
    '</dl><div class="versions"><label for="version">Version history</label><select id="version">' +
    a.versions
      .map(
        (ver) =>
          '<option value="' +
          ver.id +
          '" ' +
          (ver.id === v.id ? "selected" : "") +
          ">v" +
          ver.number +
          " · " +
          (ver.source_job ? "Generated" : "Discovered") + (ver.approved ? " · Approved" : "") +
          "</option>",
      )
      .join("") +
    '</select></div><div class="inspector-actions"><a class="secondary" href="/api/versions/' +
    v.id +
    '/model?download=true">' +
    icon("download") +
    "Export GLB</a>" +
    (buildKinds[a.category]
      ? '<button id="new-version" class="square" aria-label="Generate a new version" title="Generate a new version">' +
        icon("plus") +
        "</button>"
      : "") +
    '</div><button class="secondary remove-link" id="remove-asset" aria-haspopup="dialog">' +
    icon("trash") + "Remove from library</button>" +
    (v.fit_preview ? '<a class="build-product" target="_blank" rel="noopener" href="/api/versions/' + v.id + '/files/preview">View fitted preview</a>' : "") +
    (v.body_mask ? '<a class="build-product" href="/api/versions/' + v.id + '/files/body">Export masked body GLB</a><a class="build-product" href="/api/versions/' + v.id + '/files/manifest">Export mask manifest</a>' : "");
  $("version").onchange = (e) => {
    version = e.target.value;
    renderInspector();
  };
  if ($("new-version")) $("new-version").onclick = () => openForm(a);
  $("remove-asset").onclick = () => confirmRemoval(a);
  if (previewId !== v.id && viewer) {
    previewId = v.id;
    viewer(v);
  }
  if (!$("poster").hidden && v.thumbnail) $("poster").style.backgroundImage = "url(" + v.thumbnail + ")";
}
function choose(id) {
  current = id;
  version = preferred(asset())?.id;
  renderInspector();
  renderCards();
}
function renderLibrary() {
  $("categories").innerHTML = Object.entries(categories)
    .map(
      ([c, i]) =>
        '<button class="category ' +
        (c === category ? "active" : "") +
        '" data-cat="' +
        c +
        '" title="' +
        c +
        '">' +
        icon(i) +
        c +
        '<span class="counter">' +
        assets.filter((a) => a.category === c).length +
        "</span></button>",
    )
    .join("");
  const visible = ordered();
  if (!visible.some((a) => a.id === current)) current = visible[0]?.id;
  renderCards();
  renderInspector();
  subtitle();
}
function renderRemoved() {
  $("removed-list").innerHTML = removed.map((a) => `
    <div class="removed-row">
      <div><strong>${esc(a.name)}</strong><small>${esc(a.path)}</small></div>
      <div class="removed-actions">
        <button class="secondary" data-restore="${esc(a.id)}" aria-label="Restore ${esc(a.name)}" ${a.deleting ? "disabled" : ""}>Restore</button>
        <button class="secondary delete-button" data-delete="${esc(a.id)}" aria-haspopup="dialog" aria-label="Delete ${esc(a.name)} permanently">${icon("trash")}${a.deleting ? "Finish deletion" : "Delete permanently"}</button>
      </div>
    </div>`).join("") || '<p class="empty">No removed assets.</p>';
}
function confirmRemoval(a, permanent = false) {
  const dialog = $("remove-dialog");
  $("remove-title").textContent = permanent ? "Permanently delete “" + a.name + "”?" : "Remove “" + a.name + "” from the library?";
  $("remove-description").textContent = permanent
    ? (a.version_count === 1
        ? "This deletes 1 GLB version from disk."
        : "This deletes all " + a.version_count + " GLB versions from disk, including the file below.") +
      " This cannot be undone."
    : "All versions move to Removed assets, where you can restore them. The files stay on disk.";
  $("delete-path").textContent = permanent ? a.path : "";
  $("delete-path").hidden = !permanent;
  $("confirm-remove").textContent = permanent ? "Delete permanently" : "Remove from library";
  $("confirm-remove").classList.toggle("delete-button", permanent);
  dialog.returnValue = "";
  dialog.onclose = () => {
    if (dialog.returnValue === "remove") changeRemoval(a, permanent ? "delete" : "remove");
  };
  dialog.showModal();
}
async function changeRemoval(a, action) {
  try {
    await api("/api/assets/" + a.id + "/" + action, { method: "POST" });
    await library();
    toast(a.name + { remove: " removed from library.", restore: " restored to library.", delete: " permanently deleted." }[action]);
  } catch (e) {
    toast(e.message);
    await library().catch(() => {});
  }
}
$("removed-list").onclick = (event) => {
  const button = event.target.closest("[data-restore], [data-delete]");
  if (button) {
    const a = removed.find((entry) => entry.id === (button.dataset.delete || button.dataset.restore));
    if (!a) return;
    if (button.dataset.delete) confirmRemoval(a, true);
    else changeRemoval(a, "restore");
  }
};
$("categories").onclick = (e) => {
  const b = e.target.closest("[data-cat]");
  if (b) {
    category = b.dataset.cat;
    switchPage("library");
    renderLibrary();
  }
};
document.querySelectorAll("[data-page]").forEach(
  (b) =>
    (b.onclick = () => {
      category = "";
      switchPage(b.dataset.page);
      renderLibrary();
    }),
);
document.querySelector(".brand").onclick = () => {
  category = "";
  switchPage("library");
  renderLibrary();
};
$("cards").onclick = (e) => {
  const remove = e.target.closest("[data-remove]");
  if (remove) {
    const a = assets.find((entry) => entry.id === remove.dataset.remove);
    if (a) confirmRemoval(a);
    return;
  }
  const b = e.target.closest(".card");
  if (b) {
    choose(b.dataset.id);
    if (innerWidth < 800) $("viewer-panel").scrollIntoView({ behavior: "smooth", block: "start" });
  }
};
$("search").oninput = renderLibrary;
$("sort").onchange = renderCards;
async function library(force = false) {
  const data = await api("/api/library" + (force ? "/scan" : ""), force ? { method: "POST" } : undefined);
  const k = JSON.stringify(data);
  if (k !== libraryKey) {
    libraryKey = k;
    assets = data.assets;
    workshop?.reconcile(assets);
    animation?.reconcile(assets);
    if (page === "refinement") refinement.refresh(assets);
    removed = data.removed;
    motions = data.motions || [];
    $("workspace-name").textContent = data.workspace;
    renderLibrary();
    if (page === "removed") renderRemoved();
    if (page === "jobs") renderJobs();
  }
}
$("scan").onclick = async () => {
  try {
    await library(true);
    toast("Workspace rescanned");
  } catch (e) {
    toast(e.message);
  }
};
function versionOptions(select, include, first, prefer) {
  select.replaceChildren(new Option(first, ""));
  for (const a of assets) {
    for (const v of a.versions.filter((v) => include(a, v))) {
      select.add(new Option(a.name + " · v" + v.number + " · " + v.path, v.id));
      if (v.path === prefer) select.value = v.id;
    }
  }
}
function showFields(el, show) {
  el.hidden = !show;
  el.querySelectorAll("input, select").forEach((field) => { field.disabled = !show; });
}
function configureForm(resetBudget = false) {
  const form = $("generate-form"), k = $("build-kind").value, slot = $("slot").value;
  const equipment = k === "equipment", vest = equipment && slot === "vest";
  showFields($("character-options"), k === "character");
  showFields($("equipment-options"), equipment);
  showFields($("layer-field"), equipment && !vest);
  showFields($("mask-field"), equipment && slot === "torso");
  $("layer-label").textContent = slot === "legs" ? "Vest layer (optional)" : "Trouser layer (optional)";
  $("fit-character").required = equipment;
  $("motion").required = k === "character";
  showFields($("source-field"), k !== "prop" && !vest);
  const librarySource = !$("source-version").disabled && $("source-version").value;
  showFields($("upload-field"), !vest && !librarySource);
  $("upload-label").textContent = k === "prop" ? "Reference image" : "Reference image or unrigged GLB";
  $("image").accept = "image/png,image/jpeg,image/webp" + (k === "prop" ? "" : ",.glb");
  $("upload-limits").textContent = k === "prop" ? "PNG, JPG or WebP · Up to 20 MB" : "Images up to 20 MB · GLB up to 512 MB";
  $("image").required = !$("image").disabled;
  showFields(form.elements.triangles.closest("label"), !vest);
  showFields(form.elements.steps.closest("label"), k === "prop");
  showFields(form.elements.seed.closest("label"), k === "prop");
  if (resetBudget) form.elements.triangles.value = equipment ? (slot === "torso" ? 24000 : 18000) : 50000;
  $("form-engine").textContent = {prop: "Local Pixal3D", character: "MIA + Blender", equipment: "Blender"}[k];
}
function openForm(a, baseVersion) {
  target = a?.id || "";
  $("generate-form").reset();
  $("build-kind").value = buildKinds[a?.category] || "prop";
  $("build-kind").disabled = !!a;
  $("asset-name").value = a?.name || "";
  $("asset-name").readOnly = !!a;
  $("file-name").textContent = "Choose a file or drop it here";
  $("image-preview").hidden = true;
  $("form-title").textContent = a ? "Generate a new version" : "Generate asset";
  $("form-error").textContent = "";
  versionOptions($("source-version"), (_, v) => !v.clips.length && !v.skins, "Upload a file");
  versionOptions($("fit-character"), (a, v) => a.category === "Characters" && v.skins && v.clips.length,
    "Choose an animated character", "characters/human_male/bald_guy_walking.glb");
  versionOptions($("fit-layer"), (a, v) => a.category === "Equipment" && v.skins && v.clips.length, "None");
  $("motion").replaceChildren(...motions.map((m) => new Option(m, m)));
  if (motions.includes("walking.fbx")) $("motion").value = "walking.fbx";
  if (!motions.length) $("motion").add(new Option("Add an FBX to animations/", ""));
  const source = a && jobs.find(job => job.id === (baseVersion || vOf(a))?.source_job)?.params;
  const previous = source?.refinement ? jobs.find(job => job.id === source.generator_job)?.params : source;
  if (previous) {
    const form = $("generate-form");
    if (previous.slot) $("slot").value = previous.slot;
    if (previous.pose) form.elements.pose.value = previous.pose;
    if (previous.clearance) form.elements.clearance.value = previous.clearance;
    form.elements.body_mask.checked = !!previous.body_mask;
    for (const [id, value] of [["fit-character", previous.character_version], ["fit-layer", previous.layer_version],
                               ["source-version", previous.source_version], ["motion", previous.motion?.split("/").pop()]]) {
      if (value && Array.from($(id).options).some((o) => o.value === value)) $(id).value = value;
    }
    if (previous.steps) form.elements.steps.value = previous.steps;
    if (previous.seed !== undefined) form.elements.seed.value = previous.seed;
  }
  configureForm(true);
  if (previous?.triangles) $("triangle-budget").value = previous.triangles;
  $("generate-dialog").showModal();
}
$("build-kind").onchange = () => configureForm(true);
$("slot").onchange = () => { $("fit-layer").value = ""; configureForm(true); };
$("source-version").onchange = () => configureForm();
$("create").onclick = () => openForm();
$("close").onclick = () => $("generate-dialog").close();
let blobUrl;
$("image").onchange = () => {
  const f = $("image").files[0];
  if (blobUrl) URL.revokeObjectURL(blobUrl);
  if (f) {
    $("image-preview").hidden = !f.type.startsWith("image/");
    if (!$("image-preview").hidden) {
      blobUrl = URL.createObjectURL(f);
      $("image-preview").src = blobUrl;
    }
    $("file-name").textContent = f.name;
    if (!$("asset-name").value) $("asset-name").value = f.name.replace(/\.[^.]+$/, "").replace(/[_-]/g, " ");
  }
};
$("generate-form").onsubmit = async (e) => {
  e.preventDefault();
  const btn = e.submitter;
  btn.disabled = true;
  const data = new FormData(e.target);
  data.set("kind", $("build-kind").value);
  if (target) data.set("asset", target);
  try {
    const j = await api("/api/jobs", { method: "POST", body: data });
    $("generate-dialog").close();
    category = "";
    selectJob(j.id);
    await getJobs();
    switchPage("jobs");
  } catch (err) {
    $("form-error").textContent = err.message;
  } finally {
    btn.disabled = false;
  }
};
function selectJob(id) {
  selectedJob = id;
  offset = 0;
  log = "";
}
function renderJobs() {
  if (!selectedJob && jobs.length) selectJob(jobs[0].id);
  $("jobs-list").innerHTML = jobs.length
    ? jobs
        .map(
          (j) =>
            '<button class="job-row ' +
            (j.id === selectedJob ? "selected" : "") +
            '" data-job="' +
            j.id +
            '"><span><strong>' +
            esc(j.name) +
            "</strong><small>" +
            new Date(j.created * 1000).toLocaleString() +
            '</small></span><span class="job-state ' +
            esc(j.state) +
            '">' +
            esc(j.state) +
            "</span>" +
            icon("arrow") +
            "</button>",
        )
        .join("")
    : '<p class="empty">No jobs yet. Generate a prop from a reference image to get started.</p>';
  const j = jobs.find((j) => j.id === selectedJob);
  $("job-detail").hidden = !j;
  if (!j) return;
  const active = j.state === "running" || j.state === "queued";
  const isRemoved = removed.some((a) => a.id === j.asset);
  const node = j.progress,
    steps = node?.total > 0;
  const duration = j.started && j.finished ? Math.max(0, Math.round(j.finished - j.started)) : null;
  const timeText = duration === null ? "" : " · " + Math.floor(duration / 60) + "m " + (duration % 60) + "s";
  const detail = node
    ? " · " + esc(node.node) + (steps ? " (" + Number(node.value) + " / " + Number(node.total) + ")" : "")
    : "";

  $("job-detail").innerHTML =
    "<h2>" +
    esc(j.name) +
    "</h2><p>" +
    esc(j.stage) +
    detail +
    timeText +
    " · " +
    esc([j.kind, j.params.refinement?.operation, j.params.slot, j.params.motion?.split("/").pop(),
      j.params.refinement?.triangles && fmt(j.params.refinement.triangles) + " target triangles",
      j.params.triangles && fmt(j.params.triangles) + " target triangles",
      j.params.steps && j.params.steps + " steps · Seed " + j.params.seed,
      j.params.clearance && j.params.clearance + " m clearance"].filter(Boolean).join(" · ")) +
    "</p>" +
    (active
      ? '<progress aria-label="' +
        esc(node?.node || j.stage) +
        '" ' +
        (steps ? 'value="' + Number(node.value) + '" max="' + Number(node.total) + '"' : "") +
        "></progress>"
      : "") +
    (j.error ? "<p>" + esc(j.error) + "</p>" : "") +
    (!j.asset
      ? "<p>This asset was permanently deleted.</p>"
      : isRemoved
      ? "<p>This asset is in Removed assets.</p>"
      : j.state === "completed"
        ? '<button id="view-result" class="secondary">Open generated version ' + icon("arrow") + "</button>"
        : !active
          ? '<button id="retry" class="secondary">Retry job</button>'
          : "") +
    '<p>Execution log</p><pre id="log"></pre>';
  $("log").textContent = log || "Waiting for worker output…";
  if ($("view-result"))
    $("view-result").onclick = async () => {
      await library();
      if (!assets.some((a) => a.id === j.asset)) return toast("This asset is unavailable in the library.");
      category = "";
      $("search").value = "";
      switchPage("library");
      choose(j.asset);
      version = j.id;
      renderInspector();
    };
  if ($("retry"))
    $("retry").onclick = async () => {
      try {
        const next = await api("/api/jobs/" + j.id + "/retry", { method: "POST" });
        selectJob(next.id);
        await getJobs();
      } catch (e) {
        toast(e.message);
      }
    };
}
$("jobs-list").onclick = (e) => {
  const b = e.target.closest("[data-job]");
  if (b) {
    selectJob(b.dataset.job);
    renderJobs();
  }
};
async function getJobs() {
  const list = await api("/api/jobs");
  const k = JSON.stringify(list);
  if (k !== jobKey) {
    jobs = list;
    jobKey = k;
    refinement?.jobs(jobs);
    subtitle();
    if (page === "jobs") renderJobs();
  }
}
async function poll() {
  try {
    await getJobs();
    if (page === "jobs" && selectedJob) {
      const id = selectedJob,
        from = offset;
      const d = await api("/api/jobs/" + id + "/logs?offset=" + from);
      if (id === selectedJob && from === offset) {
        offset = d.offset;
        log = (log + d.text).slice(-150000);
        const el = $("log");
        if (el && log && (d.text || el.textContent !== log)) {
          const bottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 20;
          el.textContent = log;
          if (bottom) el.scrollTop = el.scrollHeight;
        }
      }
    }
    $("connection").textContent = "Local session";
  } catch (e) {
    $("connection").textContent = "Disconnected";
  }
  setTimeout(poll, 1200);
}
try {
  const { createViewer } = await import("./viewer.js");
  viewer = createViewer();
} catch (e) {
  for (const id of ["grid", "wire", "reset"]) $(id).disabled = true;
  viewer = (v) => {
    $("poster").style.backgroundImage = v?.thumbnail ? "url(" + v.thumbnail + ")" : "none";
    $("view-message").textContent = "WebGL unavailable · Static preview";
  };
}
refinement = createRefinement(api, toast, library, openForm);
animation = createAnimations(api, v=>viewer?.(v), (...args)=>viewer?.setRange?.(...args));
workshop = createWorkshop(api, (v) => viewer?.(v), toast);
try {
  await library();
} catch (e) {
  toast(e.message);
}
poll();
setInterval(() => library().catch(() => {}), 4500);
