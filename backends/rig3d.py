#!/usr/bin/env python3
"""Local Make-It-Animatable v1 mesh rigging, without a web server."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

from config.paths import APP_ROOT, CONDA_ROOT, MIA_DIR

DEFAULT_REPO = MIA_DIR
DEFAULT_ENV = CONDA_ROOT / 'envs/mia'
CHECKPOINTS = ('bw.pth', 'bw_normal.pth', 'joints.pth', 'joints_coarse.pth', 'pose.pth')


def absolute(value):
    return Path(value).expanduser().resolve()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model', nargs='?', type=absolute, help='Textured humanoid GLB')
    parser.add_argument('-o', '--output', type=absolute, help='Output FBX (default: next to input)')
    parser.add_argument('--animation', type=absolute, help='Optional compatible Mixamo FBX motion')
    parser.add_argument('--pose', choices=('T-pose', 'A-pose', 'No'), default='T-pose', help='Input rest pose')
    parser.add_argument('--fingers', action='store_true', help='Predict individual finger weights')
    parser.add_argument('--normals', action='store_true', help='Enable normal-aware skinning')
    parser.add_argument('--check', action='store_true', help='Load checkpoints and test local initialization')
    parser.add_argument('--repo', type=absolute, default=DEFAULT_REPO)
    parser.add_argument('--env', type=absolute, default=DEFAULT_ENV)
    args = parser.parse_args()

    if not args.check and args.model is None:
        parser.error('Provide a GLB model or use --check.')
    if args.model is not None and (not args.model.is_file() or args.model.suffix.lower() != '.glb'):
        parser.error(f'Expected an existing GLB file: {args.model}')
    if args.animation is not None and (not args.animation.is_file() or args.animation.suffix.lower() != '.fbx'):
        parser.error(f'Expected an existing FBX animation: {args.animation}')
    if not (args.repo / 'app.py').is_file():
        parser.error(f'Make-It-Animatable repository not found: {args.repo}')

    required = [args.repo / 'output/best/new' / name for name in CHECKPOINTS]
    required += [args.repo / 'data/Mixamo' / name for name in ('bones.fbx', 'bones_vroid.fbx')]
    missing = [p for p in required if not p.is_file() or p.stat().st_size < 1024]
    if missing:
        sys.exit('Missing model data (or Git LFS placeholders):\n' + '\n'.join(map(str, missing)))

    # Run in the dedicated environment, even when started from system Python.
    if Path(sys.prefix).resolve() != args.env.resolve():
        conda = CONDA_ROOT / 'bin/conda'
        if not conda.is_file():
            sys.exit(f'Conda executable not found: {conda}')
        os.execv(str(conda), [str(conda), 'run', '--no-capture-output', '-p', str(args.env),
                             'python', '-u', str(APP_ROOT / 'rig3d.py'), *sys.argv[1:]])

    output = None
    if not args.check:
        suffix = '_rigged' if args.animation is None else '_' + args.animation.stem
        output = args.output or args.model.with_name(args.model.stem + suffix + '.fbx')
        if output.suffix.lower() != '.fbx' or output.suffix != '.fbx':
            parser.error('Output must end in .fbx')
        if output.exists():
            parser.error(f'Output already exists; choose another --output: {output}')
        output.parent.mkdir(parents=True, exist_ok=True)

    os.chdir(args.repo)
    sys.path.insert(0, str(args.repo))
    os.environ['SPACES_ZERO_GPU'] = 'false'
    import torch
    import app

    # Redirect Gradio notifications to the terminal.
    app.gr.Info = lambda message, *a, **kw: print(message, flush=True)
    app.gr.Warning = lambda message, *a, **kw: print(f"Warning: {message}", flush=True)
    from app_blender import main as export_fbx
    import bpy

    if not torch.cuda.is_available():
        sys.exit('CUDA is not available in the mia environment.')
    print('GPU:', torch.cuda.get_device_name(0), flush=True)
    print('Loading Make-It-Animatable models...', flush=True)
    app.init_models()
    print('Model initialization OK.', flush=True)
    if args.check:
        return

    # MIA callbacks return dictionaries keyed by Gradio components. Headless
    # placeholders let us reuse those functions without constructing the UI.
    for name in ('state', 'output_joints_coarse', 'output_normed_input',
                 'output_sample', 'output_joints', 'output_bw', 'output_rest_lbs'):
        setattr(app, name, name)
    app.change_Model3D = lambda value=None, **kwargs: value

    started = time.monotonic()
    db = app.DB()
    # A staged copy prevents MIA from accidentally selecting a same-stem .ply.
    with tempfile.TemporaryDirectory(prefix='rig3d_') as staging:
        staged = Path(staging) / 'character.glb'
        shutil.copy2(args.model, staged)
        print('Preparing mesh...', flush=True)
        app.prepare_input(str(staged), False, 0.0, db, False)
        print('Predicting skeleton...', flush=True)
        app.preprocess(db)
        print('Predicting skin weights and pose...', flush=True)
        app.infer(args.normals, db)
        print('Post-processing skin weights...', flush=True)
        app.vis(True, 'LeftArm', not args.fingers, db)
        # Use the same exporter as the official app, omitting preview conversion.
        print('Exporting rigged FBX...', flush=True)
        export_fbx(argparse.Namespace(
            input_path=dict(mesh=db.mesh, gs=None, joints=db.joints,
                            joints_tail=db.joints_tail, bw=db.bw, pose=db.pose,
                            bones_idx_dict=dict(app.bones_idx_dict_joints),
                            pose_ignore_list=app.get_pose_ignore_list(args.pose, [])),
            output_path=str(output), template_path=app.TEMPLATE_PATH,
            keep_raw=False, rest_path=None, pose_local=False, reset_to_rest=True,
            remove_fingers=not args.fingers,
            animation_path=str(args.animation) if args.animation else None,
            retarget=bool(args.animation), inplace=True,
        ))
        rigs = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE']
        skinned = [o for o in bpy.context.scene.objects if o.type == 'MESH'
                   and len(o.vertex_groups) and any(m.type == 'ARMATURE' for m in o.modifiers)]
        if not output.is_file() or output.stat().st_size == 0 or not rigs or not skinned:
            sys.exit('Export verification failed: missing FBX, armature or skinned mesh.')
        print(f'Armatures: {len(rigs)}; bones: {sum(len(o.data.bones) for o in rigs)}; skinned meshes: {len(skinned)}')
        print(f'Saved: {output} ({output.stat().st_size / 1024**2:.1f} MiB)')
        print(f'Finished in {time.monotonic() - started:.1f}s (excluding model loading).')


if __name__ == '__main__':
    main()

    # Work around native-library crashes during interpreter shutdown.
    # main() has completed export verification and temporary-file cleanup.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)
