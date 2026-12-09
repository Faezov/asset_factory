import * as THREE from "three";
import { outfitPreview } from "./outfit-preview.js";
import { parseModel, dispose } from "./models.js";
import { OrbitControls } from "./vendor/three/controls/OrbitControls.js";
import { RoomEnvironment } from "./vendor/three/environments/RoomEnvironment.js";

const $ = (id) => document.getElementById(id);
export function createViewer() {
  const viewport = $("viewport"),
    panel = $("viewer-panel"),
    message = $("view-message");
  const renderer = new THREE.WebGLRenderer({
    antialias: true,
    alpha: true,
    powerPreference: "high-performance",
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  viewport.prepend(renderer.domElement);
  const scene = new THREE.Scene(),
    camera = new THREE.PerspectiveCamera(32, 1, 0.01, 180);
  const environment = new RoomEnvironment(),
    pmrem = new THREE.PMREMGenerator(renderer);
  const env = pmrem.fromScene(environment, 0.04);
  scene.environment = env.texture;
  scene.environmentIntensity = 0.8;
  environment.dispose();
  pmrem.dispose();
  const lights = new THREE.HemisphereLight(0xf7f7ef, 0x5d6263, 1.2);
  scene.add(lights);
  const key = new THREE.DirectionalLight(0xfff3e2, 2);
  key.position.set(-3, 5, 4);
  scene.add(key);
  const rim = new THREE.DirectionalLight(0xe2efff, 1);
  rim.position.set(4, 2, -4);
  scene.add(rim);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.minDistance = 0.5;
  controls.maxDistance = 15;
  controls.maxPolarAngle = Math.PI * 0.95;
  const floor = new THREE.Mesh(
    new THREE.PlaneGeometry(50, 50),
    new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      vertexShader:
        "varying vec2 plane;void main(){plane=position.xy;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}",
      fragmentShader:
        "varying vec2 plane;void main(){vec2 c=plane*2.5;vec2 line=abs(fract(c-.5)-.5)/fwidth(c);float g=1.-min(min(line.x,line.y),1.);float fade=exp(-.045*dot(plane,plane));gl_FragColor=vec4(.61,.65,.64,g*.30*fade);}",
    }),
  );
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -0.006;
  scene.add(floor);
  const shadowCanvas = document.createElement("canvas");
  shadowCanvas.width = 128;
  shadowCanvas.height = 128;
  const ctx = shadowCanvas.getContext("2d");
  const grad = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
  grad.addColorStop(0, "rgba(0,0,0,.58)");
  grad.addColorStop(0.56, "rgba(0,0,0,.29)");
  grad.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 128, 128);
  const shadow = new THREE.Mesh(
    new THREE.PlaneGeometry(1, 1),
    new THREE.MeshBasicMaterial({
      map: new THREE.CanvasTexture(shadowCanvas),
      transparent: true,
      depthWrite: false,
    }),
  );
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = -0.002;
  scene.add(shadow);
  let group = null,
    mixer = null,
    clips = [],
    action = null,
    loopFlags = [],
    bounds = {start:0,end:0,loop:true},
    playing = false,
    request = 0,
    wire = false,
    extent = new THREE.Vector3(2, 2, 2),
    abort = null,
    outfit = null;
  // Frame the visible shape. Box corners add excessive padding to diagonal props.
  let framingPoints = [],
    dirty = true;
  controls.addEventListener("change", () => {
    dirty = true;
  });
  function captureShape() {
    framingPoints = [];
    group.updateMatrixWorld(true);
    group.traverse((mesh) => {
      if (!mesh.isMesh || !mesh.geometry.attributes.position) return;
      const count = mesh.geometry.attributes.position.count,
        stride = Math.max(1, Math.ceil(count / 2048));
      for (let i = 0; i < count; i += stride) {
        framingPoints.push(mesh.getVertexPosition(i, new THREE.Vector3()).applyMatrix4(mesh.matrixWorld));
      }
    });
  }
  function fit() {
    dirty = true;
    const target = new THREE.Vector3(0, extent.y * 0.48, 0),
      d = new THREE.Vector3(0.94, 0.52, 1.43).normalize();
    const rot = new THREE.Matrix4().lookAt(d, new THREE.Vector3(), new THREE.Vector3(0, 1, 0));
    const right = new THREE.Vector3().setFromMatrixColumn(rot, 0),
      up = new THREE.Vector3().setFromMatrixColumn(rot, 1);
    const tan = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    let dist = 0.1;
    const p = new THREE.Vector3();
    for (const point of framingPoints) {
      p.copy(point).sub(target);
      dist = Math.max(
        dist,
        p.dot(d) + Math.max(Math.abs(p.dot(right)) / (tan * camera.aspect), Math.abs(p.dot(up)) / tan),
      );
    }
    controls.target.copy(target);
    camera.position.copy(target).addScaledVector(d, Math.max(0.55, dist * 1.16));
    controls.update();
  }
  new ResizeObserver(() => {
    const { width, height } = viewport.getBoundingClientRect();
    if (!width || !height) return;
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    fit();
  }).observe(viewport);
  function wireframe() {
    dirty = true;
    group?.traverse((o) => {
      if (o.isMesh) for (const m of [].concat(o.material)) m.wireframe = wire;
    });
  }
  function play(on) {
    if (on && action && action.time >= bounds.end) seek(bounds.start);
    playing = on;
    $("play").innerHTML = window.icon(on ? "pause" : "play");
    $("play").setAttribute("aria-label", on ? "Pause animation" : "Play animation");
  }
  function seek(time) {
    if (!action) return;
    action.time = time;
    action.paused = true;
    mixer.update(0);
    dirty = true;
  }
  function setRange(start,end,loop) {
    if (!action || !Number.isFinite(start) || !Number.isFinite(end) ||
        start < 0 || end > action.getClip().duration + 1e-6 || start >= end) return false;
    bounds = {start,end:Math.min(end,action.getClip().duration),loop};
    if (action.time < start || action.time >= end) seek(start);
    dirty = true;
    return true;
  }
  function choose(i) {
    dirty = true;
    mixer?.stopAllAction();
    action = null;
    $("clips").value = String(i);
    $("scrub").disabled = $("play").disabled = !clips[i];
    if (!mixer || !clips[i]) {
      play(false);
      $("scrub").value = 0;
      $("clip-time").textContent = "0.0s";
      return;
    }
    action = mixer.clipAction(clips[i]).reset().play();
    action.setLoop(THREE.LoopOnce,1);
    action.clampWhenFinished = true;
    bounds = {start:0, end:clips[i].duration, loop:loopFlags[i] ?? true};
    seek(0);
    $("scrub").value = 0;
  }
  $("grid").onclick = () => {
    dirty = true;
    floor.visible = !floor.visible;
    $("grid").classList.toggle("on", floor.visible);
    $("grid").setAttribute("aria-pressed", floor.visible);
  };
  $("wire").onclick = () => {
    wire = !wire;
    wireframe();
    $("wire").classList.toggle("on", wire);
    $("wire").setAttribute("aria-pressed", wire);
  };
  $("reset").onclick = fit;
  $("enlarge").onclick = () =>
    document.fullscreenElement ? document.exitFullscreen() : panel.requestFullscreen();
  $("play").onclick = () => play(!playing);
  $("clips").onchange = (e) => choose(+e.target.value);
  $("scrub").oninput = (e) => {
    dirty = true;
    if (action) {
      seek(bounds.start + (bounds.end-bounds.start) * +e.target.value);
    }
  };
  const clock = new THREE.Clock();
  renderer.setAnimationLoop(() => {
    const delta = Math.min(clock.getDelta(), 0.1);
    if (!viewport.offsetWidth || document.hidden) return;
    controls.update();
    if (!dirty && !(playing && action)) return;
    dirty = false;
    if (mixer && action) {
      if (playing) {
        let time = action.time + delta * Number($("speed").value);
        if (time >= bounds.end) {
          if (bounds.loop && bounds.end > bounds.start) time = bounds.start + (time-bounds.start) % (bounds.end-bounds.start);
          else { time=bounds.end; play(false); }
        }
        seek(time);
      }
      $("scrub").value = (action.time-bounds.start) / (bounds.end-bounds.start || 1);
      $("clip-time").textContent = action.time.toFixed(1) + "s";
    }
    renderer.render(scene, camera);
  });
  function clearModel() {
    outfit?.dispose();
    outfit = null;
    if (mixer && group) {
      mixer.stopAllAction();
      mixer.uncacheRoot(group);
    }
    if (group) {
      scene.remove(group);
      dispose(group);
      group = null;
    }
    mixer = null;
    action = null;
    clips = [];
  }
  async function load(v) {
    dirty = true;
    const ticket = ++request;
    abort?.abort();
    abort = new AbortController();
    if (v?.localSwap && outfit?.apply(v.config)) {
      message.textContent = "";
      return true;
    }
    const keepView = Boolean(v?.preserve && group);
    if (!keepView) {
      clearModel();
      shadow.visible = false;
      $("playback").hidden = true;
      play(false);
      $("poster").style.backgroundImage = v?.thumbnail ? "url(" + v.thumbnail + ")" : "none";
      $("poster").hidden = false;
    }
    if (!v) {
      message.textContent = "Select an asset to preview";
      return;
    }
    message.textContent = keepView ? "Updating outfit…" : "Loading model…";
    try {
      const response = await fetch(v.url || "/api/versions/" + v.id + "/model", { ...v.options, signal: abort.signal });
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw Error(typeof error.detail === "string" ? error.detail : "Model unavailable");
      }
      const bytes = await response.arrayBuffer();
      if (ticket !== request) return;
      const gltf = await parseModel(bytes);
      if (ticket !== request) {
        dispose(gltf.scene);
        return;
      }
      const nextOutfit = v.workshop ? await outfitPreview(gltf) : null;
      if (ticket !== request) {
        nextOutfit?.dispose();
        dispose(gltf.scene);
        return;
      }
      const wasPlaying = keepView && playing;
      const oldTime = keepView && action ? action.time : 0;
      const priorTransform = keepView ? { scale: group.scale.clone(), position: group.position.clone() } : null;
      if (keepView) clearModel();
      outfit = nextOutfit;
      group = new THREE.Group();
      group.add(gltf.scene);
      scene.add(group);
      clips = gltf.animations;
      loopFlags = (gltf.parser.json.animations || []).map(a => a.extras?.loop ?? true);
      if (clips.length) {
        mixer = new THREE.AnimationMixer(group);
        const options = clips.map((c, i) => {
          const label = v.labels?.[i] || c.name || "Clip " + (i + 1);
          return new Option(label, i);
        });
        if (v.workshop) options.unshift(new Option("Rest pose", -1));
        $("clips").replaceChildren(...options);
        choose(v.clip ?? 0);
        if (action && keepView) {
          action.time = oldTime % (action.getClip().duration || 1);
          mixer.update(0);
          play(wasPlaying);
        }
      }
      $("speed").value = String(v.speed ?? 1);
      const box = new THREE.Box3().setFromObject(group, true),
        center = box.getCenter(new THREE.Vector3()),
        size = box.getSize(new THREE.Vector3());
      const scale = 2.8 / (Math.max(size.x, size.y, size.z) || 1);
      group.scale.setScalar(scale);
      group.position.set(-center.x * scale, -box.min.y * scale, -center.z * scale);
      if (priorTransform) {
        group.scale.copy(priorTransform.scale);
        group.position.copy(priorTransform.position);
      } else extent = size.multiplyScalar(scale);
      shadow.scale.set(Math.max(0.6, extent.x * 1.38), Math.max(0.55, extent.z * 1.4), 1);
      shadow.visible = true;
      if (clips.length) {
        $("playback").hidden = false;
      }
      captureShape();
      wireframe();
      if (!keepView) fit();
      message.textContent = "";
      $("poster").hidden = true;
      dirty = true;
      return true;
    } catch (e) {
      if (ticket === request) {
        message.textContent = "Preview unavailable · " + e.message;
        if (v.workshop || v.animation) throw e;
      }
    }
  }
  load.setRange=setRange;
  return load;
}
