extends SceneTree

func _initialize() -> void:
    call_deferred("check_character")

func fail(message: String) -> void:
    push_error(message)
    quit(1)

func check_character() -> void:
    var args := OS.get_cmdline_user_args()
    if args.size() < 2 or args.size() > 3:
        fail("Expected absolute GLB, JSON report and optional viewport PNG paths")
        return
    # The editor build also exposes its intermediate ImporterMesh. Register
    # Godot's runtime converter so this checks the actual game mesh.
    var convert := GLTFDocumentExtensionConvertImporterMesh.new()
    GLTFDocument.register_gltf_document_extension(convert)
    var doc := GLTFDocument.new()
    var state := GLTFState.new()
    if doc.append_from_file(args[0], state) != OK:
        fail("GLB import failed")
        return
    var character := doc.generate_scene(state)
    if character == null:
        fail("Empty scene")
        return
    var viewport := SubViewport.new()
    viewport.size = Vector2i(680, 680)
    viewport.world_3d = World3D.new()
    viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
    root.add_child(viewport)
    viewport.add_child(character)
    var rigs := character.find_children("*", "Skeleton3D", true, false)
    var parts := character.find_children("*", "MeshInstance3D", true, false)
    var players := character.find_children("*", "AnimationPlayer", true, false)
    if rigs.size() != 1 or parts.size() != 1 or players.size() != 1:
        fail("Expected one rig, mesh and player; found %d, %d, %d" % [rigs.size(), parts.size(), players.size()])
        return
    var rig: Skeleton3D = rigs[0]
    var part: MeshInstance3D = parts[0]
    var player: AnimationPlayer = players[0]
    var material: BaseMaterial3D = part.get_active_material(0)
    if part.skin == null or part.get_node_or_null(part.skeleton) != rig or material == null:
        fail("Skin or material binding failed")
        return
    var clips := player.get_animation_list()
    if clips.size() != 1 or rig.get_bone_count() != 22:
        fail("Unexpected animation or skeleton inventory")
        return
    if material.albedo_texture == null or material.normal_texture == null or not material.normal_enabled:
        fail("Missing albedo or normal map")
        return
    if material.roughness_texture == null or material.metallic_texture == null or not material.ao_enabled or material.ao_texture == null:
        fail("Missing occlusion, roughness or metallic texture")
        return
    var clip := clips[0]
    var duration := player.get_animation(clip).length
    player.play(clip)
    player.seek(duration * 0.12, true)
    player.advance(0.0)
    var positions: Array[Vector3] = []
    for i in rig.get_bone_count():
        positions.append((rig.global_transform * rig.get_bone_global_pose(i)).origin)
    player.seek(duration * 0.62, true)
    player.advance(0.0)
    var delta := 0.0
    for i in rig.get_bone_count():
        delta = maxf(delta, positions[i].distance_to((rig.global_transform * rig.get_bone_global_pose(i)).origin))
    if delta <= 0.0001:
        fail("Clip did not move the skeleton")
        return
    var report := {"godot": Engine.get_version_info().string, "clip": str(clip), "duration_seconds": duration,
        "bones": rig.get_bone_count(), "mesh": str(part.name), "max_joint_motion_m": delta,
        "albedo_dimensions": str(material.albedo_texture.get_size()), "normal_dimensions": str(material.normal_texture.get_size()),
        "orm_dimensions": str(material.roughness_texture.get_size())}
    if args.size() == 3:
        player.pause()
        var camera := Camera3D.new()
        var environment := Environment.new()
        environment.background_mode = Environment.BG_COLOR
        environment.background_color = Color(0.22, 0.24, 0.28)
        environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
        environment.ambient_light_color = Color.WHITE
        environment.ambient_light_energy = 0.55
        camera.environment = environment
        viewport.add_child(camera)
        camera.position = Vector3(1.15, 1.22, 3.4)
        camera.look_at(Vector3(0, 0.90, 0))
        camera.projection = Camera3D.PROJECTION_ORTHOGONAL
        camera.size = 2.15
        camera.current = true
        var key := DirectionalLight3D.new()
        viewport.add_child(key)
        key.rotation_degrees = Vector3(-32, -28, 0)
        key.light_energy = 1.1
        await RenderingServer.frame_post_draw
        await RenderingServer.frame_post_draw
        var picture := viewport.get_texture().get_image()
        if picture == null or picture.save_png(args[2]) != OK:
            fail("Could not capture the rendered viewport")
            return
        report["render"] = args[2].get_file()
    var file := FileAccess.open(args[1], FileAccess.WRITE)
    if file == null:
        fail("Could not write verification report")
        return
    file.store_string(JSON.stringify(report, "  "))
    file.close()
    print(report)
    quit(0)
