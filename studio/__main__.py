"""Start Asset Factory Studio on loopback."""

import argparse
from pathlib import Path
import uvicorn
from .server import app_for

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--workspace", type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument("--port", type=int, default=8000)
args = parser.parse_args()
uvicorn.run(app_for(args.workspace), host="127.0.0.1", port=args.port, access_log=False)
