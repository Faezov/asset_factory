extends SceneTree

func fail(reason: String) -> void:
    push_error(reason)
    quit(1)

func _initialize() -> void:
    call_deferred("verify")

func verify() -> void:
    var args := OS.get_cmdline_user_args()
    var doc := GLTFDocument.new()
    var state := GLTFState.new()
    if args.size() != 2 or doc.append_from_file(args[0], state) != OK:
        fail("Could not read the fitted GLB")
        return
    var character := doc.generate_scene(state)
    if character == null:
        fail("No character scene")
        return
    root.add_child(character)
    var rigs := character.find_children("*", "Skeleton3D", true, false)
    var meshes := character.find_children("*", "MeshInstance3D", true, false)
    var players := character.find_children("*", "AnimationPlayer", true, false)
    if rigs.size() != 1 or rigs[0].get_bone_count() != 52 or meshes.size() != 2 or players.size() != 1:
        fail("Unexpected skeleton, mesh or player inventory")
        return
    var rig: Skeleton3D = rigs[0]
    var player: AnimationPlayer = players[0]
    var report := {"godot": Engine.get_version_info().string, "meshes": [], "bones": rig.get_bone_count(), "clips": {}}
    for node in meshes:
        var part: MeshInstance3D = node
        if part.get_node_or_null(part.skeleton) != rig or part.skin == null:
            fail("Missing skin binding on " + str(part.name))
            return
        var material := part.get_active_material(0)
        if material == null or material.get("albedo_texture") == null:
            fail("Missing base color on " + str(part.name))
            return
        report.meshes.append(str(part.name))
    var clips := player.get_animation_list()
    if clips.size() != 3:
        fail("Unexpected animation count")
        return
    for clip in ["idle", "walking", "running"]:
        if not player.has_animation(clip):
            fail("Missing clip " + clip)
            return
        var duration := player.get_animation(clip).length
        player.play(clip)
        player.seek(duration * 0.15, true)
        player.advance(0.0)
        var before: Array[Transform3D] = []
        for i in rig.get_bone_count():
            before.append(rig.get_bone_global_pose(i))
        player.seek(duration * 0.65, true)
        player.advance(0.0)
        var motion := 0.0
        for i in rig.get_bone_count():
            motion = maxf(motion, before[i].origin.distance_to(rig.get_bone_global_pose(i).origin))
        if motion < 0.00001:
            fail("Static animation in Godot: " + clip)
            return
        report.clips[clip] = {"duration_seconds": duration, "maximum_joint_displacement_m": motion}
    var file := FileAccess.open(args[1], FileAccess.WRITE)
    if file == null:
        fail("Could not save Godot report")
        return
    file.store_string(JSON.stringify(report, "  "))
    file.close()
    print(JSON.stringify(report))
    quit(0)
