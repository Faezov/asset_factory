"""Run the stock optimizer at three budgets, using its independent Blender reimport check."""
from pathlib import Path
import argparse
import subprocess
import sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--weld-seams',action='store_true')
    args=parser.parse_args()
    for count in (100000,50000,25000):
        stem=f'walk_{count//1000}k'
        if args.weld_seams: stem+='_seams'
        out=HERE/(stem+'.glb')
        if out.exists():
            print(f'Using {out}',flush=True)
            continue
        cmd=[sys.executable,'-u',str(ROOT/'optimized3d_v2.py'),str(HERE/'walking.fbx'),
             '--triangles',str(count),'-o',str(out)]
        if args.weld_seams: cmd.append('--weld-seams')
        subprocess.run(cmd,check=True)
        print(f'Validated {out}',flush=True)
