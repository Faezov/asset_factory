import * as THREE from "three";
import { GLTFLoader } from "./vendor/three/loaders/GLTFLoader.js";

export async function parseModel(bytes) {
  const manager = new THREE.LoadingManager();
  manager.setURLModifier(url => {
    if (/^(blob:|data:)/.test(url)) return url;
    throw Error("External model resources are unsupported");
  });
  return new GLTFLoader(manager).parseAsync(bytes, "");
}

export function dispose(root) {
  const resources = new Set(),
    images = new Set();
  root.traverse((o) => {
    if (!o.isMesh) return;
    resources.add(o.geometry);
    if (o.skeleton) resources.add(o.skeleton);
    for (const mat of [].concat(o.material)) {
      resources.add(mat);
      for (const val of Object.values(mat))
        if (val?.isTexture) {
          resources.add(val);
          if (val.source?.data?.close) images.add(val.source.data);
        }
    }
  });
  resources.forEach((r) => r.dispose());
  images.forEach((im) => im.close());
}
