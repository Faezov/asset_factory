"""Start Asset Factory Studio on loopback."""

import argparse
from pathlib import Path
import uvicorn
from config.paths import workspace_path
from .server import app_for

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--workspace", type=Path, help="Asset workspace (or ASSET_FACTORY_WORKSPACE)")
parser.add_argument("--port", type=int, default=8000)
args = parser.parse_args()
uvicorn.run(app_for(workspace_path(args.workspace)), host="127.0.0.1", port=args.port, access_log=False)
