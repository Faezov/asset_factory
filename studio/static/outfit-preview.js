// The GLB records each removable node and both validated index streams of a masked body.
export async function outfitPreview(gltf) {
  const loaded = gltf.parser.json.extras.assetFactoryOutfit;
  const pieces = new Map();
  let body, masked, full;
  gltf.scene.traverse(node => {
    if (node.userData.equipmentSlot) pieces.set(node.userData.equipmentSlot, node);
    if (node.isMesh && node.userData.assetFactoryBodyIndices) body = node;
  });
  if (body) {
    masked = body.geometry;
    const index = await gltf.parser.getDependency("accessor", body.userData.assetFactoryBodyIndices.full);
    full = masked.clone().setIndex(index);
  }
  return {
    apply(next) {
      if (next.character !== loaded.character || (next.mask && !body)) return false;
      for (const slot of ["torso", "legs"]) {
        if (next[slot] && (next[slot] !== loaded[slot] || !pieces.has(slot))) return false;
      }
      for (const [slot, node] of pieces) node.visible = Boolean(next[slot]);
      if (body) body.geometry = next.mask ? masked : full;
      return true;
    },
    dispose() {
      if (body) (body.geometry === masked ? full : masked).dispose();
    }
  };
}
