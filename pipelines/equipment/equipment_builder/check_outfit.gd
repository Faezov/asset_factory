extends SceneTree

func _initialize() -> void:
    call_deferred("review")

func load_glb(path: String) -> Node:
    var doc := GLTFDocument.new()
    var data := GLTFState.new()
    if doc.append_from_file(path, data) != OK:
        return null
    return doc.generate_scene(data)

func equip(view: SubViewport, target: Skeleton3D, path: String) -> MeshInstance3D:
    var equipment := load_glb(path)
    if equipment == null:
        return null
    view.add_child(equipment)
    var rigs := equipment.find_children("*", "Skeleton3D", true, false)
    var parts := equipment.find_children("*", "MeshInstance3D", true, false)
    if rigs.size() != 1 or parts.size() != 1:
        return null
    var transport: Skeleton3D = rigs[0]
    var piece: MeshInstance3D = parts[0]
    var skin := piece.skin
    if skin == null or transport.get_bone_count() != target.get_bone_count():
        return null
    for bind in skin.get_bind_count():
        var name := skin.get_bind_name(bind)
        if name == &"":
            name = transport.get_bone_name(skin.get_bind_bone(bind))
        var old := transport.find_bone(name)
        var bone := target.find_bone(name)
        if old < 0 or bone < 0:
            return null
        skin.set_bind_name(bind, name)
        skin.set_bind_bone(bind, bone)
    piece.reparent(target, true)
    piece.skeleton = piece.get_path_to(target)
    equipment.free()
    return piece

func review() -> void:
    var args := OS.get_cmdline_user_args()
    if args.size() != 5 and args.size() != 7:
        push_error("Expected character, trousers, shirt, report and PNG paths")
        quit(1)
        return
    var converter := GLTFDocumentExtensionConvertImporterMesh.new()
    GLTFDocument.register_gltf_document_extension(converter)
    var view := SubViewport.new()
    view.size = Vector2i(680, 680)
    view.world_3d = World3D.new()
    view.render_target_update_mode = SubViewport.UPDATE_ALWAYS
    root.add_child(view)
    var character := load_glb(args[0])
    if character == null:
        quit(1)
        return
    view.add_child(character)
    var rig: Skeleton3D = character.find_children("*", "Skeleton3D", true, false)[0]
    var player: AnimationPlayer = character.find_children("*", "AnimationPlayer", true, false)[0]
    var original_body: MeshInstance3D = character.find_children("*", "MeshInstance3D", true, false)[0]
    var trousers := equip(view, rig, args[1])
    var shirt := equip(view, rig, args[2])
    var parts := character.find_children("*", "MeshInstance3D", true, false)
    if shirt == null or trousers == null or parts.size() != 3:
        quit(1)
        return
    for part in parts:
        if part.get_node_or_null(part.skeleton) != rig:
            push_error("Mesh bound to a different skeleton")
            quit(1)
            return
    shirt.hide()
    if not trousers.is_visible_in_tree() or shirt.is_visible_in_tree():
        quit(1)
        return
    shirt.show()
    var mask_controller
    var mask_test := false
    if args.size() == 7:
        var hashes = JSON.parse_string(FileAccess.get_file_as_string(args[6]))
        if typeof(hashes) != TYPE_DICTIONARY or FileAccess.get_sha256(args[0]) != hashes.get("body_sha256") or FileAccess.get_sha256(args[2]) != hashes.get("shirt_sha256") or FileAccess.get_sha256(args[5]) != hashes.get("variant_sha256"):
            push_error("Body mask does not match equipped assets")
            quit(1)
            return
        var variant := load_glb(args[5])
        if variant == null:
            quit(1)
            return
        var variant_mesh: MeshInstance3D = variant.find_children("*","MeshInstance3D",true,false)[0]
        var full := original_body.mesh
        var skin := original_body.skin
        var worn := variant_mesh.mesh
        if worn.surface_get_array_index_len(0) != 3 * int(hashes.retained_triangles):
            quit(1)
            return
        mask_controller = preload("shirt_mask.gd").new()
        if not mask_controller.install(original_body,shirt,worn):
            quit(1)
            return
        variant.free()
        mask_controller.set_equipped(false)
        if original_body.mesh != full or shirt.visible or not trousers.visible:
            quit(1)
            return
        mask_controller.set_equipped(true)
        if original_body.mesh != worn or original_body.skin != skin or not shirt.visible:
            quit(1)
            return
        mask_test = true
    var clips := player.get_animation_list()
    if clips.size() != 1:
        quit(1)
        return
    player.play(clips[0])
    player.seek(8.0/30.0, true)
    player.advance(0.0)
    player.pause()
    var camera := Camera3D.new()
    var env := Environment.new()
    env.background_mode = Environment.BG_COLOR
    env.background_color = Color(0.17, 0.18, 0.19)
    env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
    env.ambient_light_color = Color.WHITE
    env.ambient_light_energy = 0.65
    camera.environment = env
    view.add_child(camera)
    camera.position = Vector3(1.25, 1.20, 3.7)
    camera.look_at(Vector3(0, 0.92, 0))
    camera.projection = Camera3D.PROJECTION_ORTHOGONAL
    camera.size = 2.08
    camera.current = true
    var light := DirectionalLight3D.new()
    view.add_child(light)
    light.rotation_degrees = Vector3(-32, -28, 0)
    light.light_energy = 1.1
    await RenderingServer.frame_post_draw
    await RenderingServer.frame_post_draw
    var picture := view.get_texture().get_image()
    if picture == null or picture.save_png(args[4]) != OK:
        quit(1)
        return
    var report := {"meshes": parts.size(), "skeletons": character.find_children("*", "Skeleton3D", true, false).size(),
        "bones": rig.get_bone_count(), "clip": clips[0], "frame": 8, "shirt_visibility_test": true,
        "body_mask_toggle": mask_test, "runtime": Engine.get_version_info().string, "render": args[4].get_file()}
    var file := FileAccess.open(args[3], FileAccess.WRITE)
    if file == null:
        quit(1)
        return
    file.store_string(JSON.stringify(report, "  "))
    print(report)
    quit(0)
