"""Optional, local ComfyUI progress observer for the Studio worker."""

import json
import time


class GenerationProgress:
    def __init__(self, path, prompt, url, client_id):
        from websockets.sync.client import connect

        self.path = path
        self.prompt = prompt
        self.socket = connect(
            url + "/ws?clientId=" + client_id,
            open_timeout=3,
            close_timeout=1,
            proxy=None,
            max_size=16 * 1024**2,
        )
        self.last_node = None

    def drain(self, job_id):
        # History remains the authority for completion. Progress messages only
        # describe the active node and any actual step counters it supplies.
        deadline = time.monotonic() + 0.15
        while time.monotonic() < deadline:
            try:
                payload = self.socket.recv(timeout=0.005)
            except TimeoutError:
                return
            if isinstance(payload, str):
                self.event(job_id, json.loads(payload))

    def event(self, job_id, event):
        data = event.get("data", {})
        if data.get("prompt_id") != job_id or event.get("type") not in ("executing", "progress"):
            return
        node = self.prompt.get(str(data.get("node")))
        if node is None:
            return
        title = node.get("_meta", {}).get("title") or node["class_type"]
        status = {"node": title}
        if event["type"] == "progress" and data.get("max", 0) > 0:
            status.update(value=data["value"], total=data["max"])
        if self.last_node != data["node"]:
            print(f"Executing {title}", flush=True)
            self.last_node = data["node"]
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(status))
        temp.replace(self.path)

    def close(self):
        self.socket.close()
