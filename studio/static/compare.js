import * as THREE from "three";
import { OrbitControls } from "./vendor/three/controls/OrbitControls.js";
import { RoomEnvironment } from "./vendor/three/environments/RoomEnvironment.js";
import { parseModel, dispose } from "./models.js";

export function createComparison(host) {
  const renderer = new THREE.WebGLRenderer({antialias: true});
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  host.prepend(renderer.domElement);
  const camera = new THREE.PerspectiveCamera(32, 1, .01, 1000);
  const controls = new OrbitControls(camera, renderer.domElement);
  const pmrem = new THREE.PMREMGenerator(renderer), room = new RoomEnvironment();
  const light = pmrem.fromScene(room, .04);
  room.dispose(); pmrem.dispose();
  const scenes = [0,1].map(() => {
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x303636);
    scene.environment = light.texture;
    scene.add(new THREE.HemisphereLight(0xf7f7ef, 0x5d6263, 1.1));
    const key = new THREE.DirectionalLight(0xfff3e2, 2);
    key.position.set(-3, 5, 4); scene.add(key);
    return scene;
  });
  const roots = [null, null], keys = ["", ""], pending = [null, null];
  function draw() {
    const width = host.clientWidth, height = host.clientHeight;
    if (!width || !height) return;
    renderer.setScissorTest(true);
    for (let i = 0; i < 2; i++) {
      const x = Math.floor(i * width / 2), w = Math.floor((i+1)*width/2) - x;
      camera.aspect = w / height; camera.updateProjectionMatrix();
      renderer.setViewport(x, 0, w, height); renderer.setScissor(x, 0, w, height);
      renderer.render(scenes[i], camera);
    }
  }
  function frame() {
    const box = new THREE.Box3();
    for (const mesh of roots) if (mesh) box.expandByObject(mesh, true);
    if (box.isEmpty()) return;
    const sphere = box.getBoundingSphere(new THREE.Sphere()), radius = Math.max(sphere.radius, .001);
    const angle = Math.atan(Math.tan(THREE.MathUtils.degToRad(16)) * Math.min(1,host.clientWidth/(2*host.clientHeight)));
    const distance = 1.05 * radius / Math.sin(angle);
    controls.target.copy(sphere.center);
    camera.position.copy(sphere.center).addScaledVector(new THREE.Vector3(.75,.32,1.45).normalize(),distance);
    camera.near = radius / 1000; camera.far = distance + radius * 300;
    controls.minDistance = radius / 16; controls.maxDistance = radius * 100;
    controls.update(); draw();
  }
  controls.addEventListener("change", draw);
  new ResizeObserver(() => {
    if (host.clientWidth && host.clientHeight) {
      renderer.setSize(host.clientWidth, host.clientHeight, false); draw();
    }
  }).observe(host);
  function release(i) {
    if (roots[i]) { scenes[i].remove(roots[i]); dispose(roots[i]); roots[i] = null; }
  }
  async function load(i, version) {
    const key = version ? version.id + ":" + (version.stamp || version.created) : "";
    if (keys[i] === key && roots[i]) return;
    pending[i]?.abort();
    const abort = new AbortController();
    pending[i] = abort; keys[i] = key;
    release(i); draw();
    if (!version) return;
    const r = await fetch("/api/versions/"+version.id+"/model?t="+encodeURIComponent(key), {signal:abort.signal});
    if (!r.ok) throw Error("Version unavailable");
    const bytes = await r.arrayBuffer();
    if (abort.signal.aborted) return;
    const model = await parseModel(bytes);
    if (abort.signal.aborted) { dispose(model.scene); return; }
    roots[i] = model.scene; scenes[i].add(model.scene); draw();
  }
  return {load, frame, clear() { for (let i=0;i<2;i++) { pending[i]?.abort(); keys[i]=""; release(i); } }};
}
