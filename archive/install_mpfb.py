#!/usr/bin/env python3
"""Install MPFB and two official CC0 asset packs using Blender in background mode."""
import argparse
import importlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

PACKS = ('makehuman_system_assets', 'shirts01')
BASE = 'https://files.makehumancommunity.org/asset_packs'


def download_pack(name, folder):
    filename = f'{name}_cc0.zip'
    path = folder / filename
    if zipfile.is_zipfile(path):
        print(f'Using cached {path}', flush=True)
        return path
    partial = path.with_suffix('.zip.part')
    try:
        print(f'Downloading {filename} ...', flush=True)
        with urllib.request.urlopen(f'{BASE}/{name}/{filename}', timeout=120) as src, partial.open('wb') as dst:
            shutil.copyfileobj(src, dst)
        if not zipfile.is_zipfile(partial):
            raise RuntimeError(f'Not a valid ZIP: {filename}')
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    return path


def worker(paths):
    import bpy
    import addon_utils
    candidates = [m.__name__ for m in addon_utils.modules() if m.__name__.split('.')[-1] == 'mpfb']
    if not candidates:
        raise RuntimeError('MPFB extension not found in this Blender installation')
    enabled = [m for m in candidates if m in bpy.context.preferences.addons]
    pkg = (enabled or candidates)[0]
    if not addon_utils.check(pkg)[1]:
        addon_utils.enable(pkg, default_set=True)
    if not addon_utils.check(pkg)[1]:
        raise RuntimeError(f'Unable to enable {pkg}')
    service = importlib.import_module(pkg + '.services.assetservice').AssetService
    location = importlib.import_module(pkg + '.services.locationservice').LocationService
    root = Path(location.get_user_data())
    print('MPFB:', pkg, '\nAsset directory:', root, flush=True)
    for path in paths:
        # Inspect the archive's actual metadata filenames rather than guessing them.
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if not n.endswith('/')]
            metadata = [n for n in names if n.startswith('packs/') and n.endswith('.json')]
            if not metadata:
                raise RuntimeError(f'Expected root-level pack metadata in {path}')
            if any(Path(n).is_absolute() or '..' in Path(n).parts for n in names):
                raise RuntimeError(f'Unsafe archive paths in {path}')
            if all((root / n).is_file() and (root / n).stat().st_size == z.getinfo(n).file_size for n in names):
                print(f'Already installed: {path.name}', flush=True)
                continue
            result = bpy.ops.mpfb.load_pack('EXEC_DEFAULT', filepath=str(path))
            if 'FINISHED' not in result:
                raise RuntimeError(f'Pack installation failed: {path}: {result}')
            missing = [n for n in names if not (root / n).is_file()]
            if missing:
                raise RuntimeError(f'Pack installation incomplete: {path}: {missing[:5]}')
            print(f'Installed: {path.name}', flush=True)
    service.update_all_asset_lists()
    print('Installed packs:', service.get_pack_names(), flush=True)
    print('Clothing assets:', len(service.list_mhclo_assets('clothes')), flush=True)
    bpy.ops.wm.save_userpref()
    print('MPFB setup complete.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blender', default=os.environ.get('BLENDER_BIN', 'blender'))
    parser.add_argument('--cache', type=Path, default=Path(__file__).resolve().parent / 'mpfb_packs')
    parser.add_argument('--skip-extension', action='store_true', help='Use an existing MPFB installation')
    args = parser.parse_args()
    blender = shutil.which(args.blender)
    if not blender:
        parser.error('Blender executable not found; specify --blender /path/to/blender')
    if not args.skip_extension:
        print('Installing MPFB from Blender Extensions ...', flush=True)
        subprocess.run([blender, '--online-mode', '--command', 'extension', 'install', '-s', '-e', 'blender_org.mpfb'], check=True)
    cache = args.cache.expanduser().resolve()
    cache.mkdir(parents=True, exist_ok=True)
    paths = [download_pack(name, cache) for name in PACKS]
    subprocess.run([blender, '--background', '--python-exit-code', '1', '--python', str(Path(__file__).resolve()), '--', '--worker', *map(str, paths)], check=True)


if __name__ == '__main__':
    if '--' in sys.argv and sys.argv[sys.argv.index('--')+1:sys.argv.index('--')+2] == ['--worker']:
        worker([Path(p) for p in sys.argv[sys.argv.index('--')+2:]])
    else:
        main()
