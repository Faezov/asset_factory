"""Review and refine a pinned version of a visible library asset."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel


class VersionRequest(BaseModel):
    stamp: str


def router(c):
    routes = APIRouter(prefix="/api/refinement")

    @routes.post("/{key}/approve")
    def approve(key: str, request: VersionRequest):
        with c.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT asset,path,stamp FROM library_versions WHERE id=?", (key,)).fetchone()
            if not row:
                raise HTTPException(404, "Version unavailable")
            path = c.file(row["path"])
            if not path.is_file() or str(row["stamp"]) != request.stamp or path.stat().st_mtime_ns != row["stamp"]:
                raise HTTPException(409, "This version changed. Rescan the library and review it again.")
            db.execute("""INSERT INTO preferred_versions(asset,version,stamp) VALUES(?,?,?)
                ON CONFLICT(asset) DO UPDATE SET version=excluded.version, stamp=excluded.stamp""",
                (row["asset"], key, row["stamp"]))
        return {"preferred": key}

    return routes
