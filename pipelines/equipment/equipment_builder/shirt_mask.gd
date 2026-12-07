extends RefCounted
## Equip an opaque shirt and its corresponding body mesh on an existing skeleton.

var body: MeshInstance3D
var shirt: MeshInstance3D
var full_body: Mesh
var equipped_body: Mesh

func install(character_mesh: MeshInstance3D, garment: MeshInstance3D, variant: Mesh) -> bool:
    if body != null or character_mesh == null or garment == null or variant == null:
        return false
    if character_mesh.mesh == null or character_mesh.skin == null or garment.skin == null:
        return false
    if character_mesh.get_node_or_null(character_mesh.skeleton) != garment.get_node_or_null(garment.skeleton):
        return false
    body = character_mesh
    shirt = garment
    full_body = body.mesh
    equipped_body = variant
    set_equipped(true)
    return true

func set_equipped(enabled: bool) -> void:
    body.mesh = equipped_body if enabled else full_body
    shirt.visible = enabled

func remove() -> void:
    set_equipped(false)
    body = null
    shirt = null
    full_body = null
    equipped_body = null
