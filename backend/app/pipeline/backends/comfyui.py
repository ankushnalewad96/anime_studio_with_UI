"""Small client for the ComfyUI HTTP API.

ComfyUI is the "GPU worker": it can run on your own NVIDIA PC, on a rented GPU
(RunPod, Vast.ai...) or on a free notebook GPU (Colab, Kaggle) behind a tunnel.
We only talk to it over HTTP, so the rest of the app never needs a GPU.
"""
from __future__ import annotations

import itertools
import time
import uuid
from pathlib import Path

import requests

from ...config import get_settings
from ...errors import UserFacingError


class ComfyError(UserFacingError):
    pass


def _unreachable(url: str) -> ComfyError:
    return ComfyError(
        f"Can't reach ComfyUI at {url}. ComfyUI is not running there, or the address is wrong. "
        "Start ComfyUI and check the address on the Settings page, "
        "or switch to Test mode in Settings to try the app without a GPU."
    )


_rr = itertools.count()


def _headers(password: str | None = None) -> dict[str, str]:
    """Headers for one server. A password (e.g. RunPod's COMFYUI_PASSWORD) is sent as a Bearer token."""
    if password:
        return {"Authorization": f"Bearer {password}"}
    h = get_settings().comfyui_auth_header
    if h and ":" in h:
        k, v = h.split(":", 1)
        return {k.strip(): v.strip()}
    return {}


def _check_auth(r: requests.Response, url: str) -> None:
    if r.status_code in (401, 403):
        raise ComfyError(
            f"ComfyUI at {url} asks for a password. On the Settings page, type the pod's COMFYUI_PASSWORD "
            "in the password box under that address, then click Save and check."
        )
    if r.status_code == 429:
        raise ComfyError(f"ComfyUI at {url} got too many wrong passwords. Wait a minute, check the password, and try again.")


def pick_server(urls: list[str] | None = None, passwords: dict[str, str] | None = None) -> str:
    """Pick the ComfyUI server with the shortest queue."""
    urls = urls or get_settings().comfyui_url_list
    passwords = passwords or {}
    if not urls:
        raise ComfyError("No ComfyUI server set. Put its address in COMFYUI_URLS.")
    best, best_len = None, None
    for u in urls:
        try:
            q = requests.get(f"{u}/queue", headers=_headers(passwords.get(u)), timeout=5).json()
            n = len(q.get("queue_running", [])) + len(q.get("queue_pending", []))
            if best_len is None or n < best_len:
                best, best_len = u, n
        except Exception:
            continue
    if best is None:
        raise _unreachable(", ".join(urls))
    return best


def combo_options(info: dict, node: str, field: str) -> list[str]:
    """File names a loader node offers, from /object_info.

    Older nodes list them as ``[[names...], {...}]``. Nodes written for ComfyUI's newer node API
    (UpscaleModelLoader since ComfyUI 0.4x, for example) send ``["COMBO", {"options": [names...]}]``."""
    try:
        inputs = info[node]["input"]
    except (KeyError, TypeError):
        return []
    for group in ("required", "optional"):
        spec = (inputs.get(group) or {}).get(field)
        if not spec:
            continue
        first = spec[0]
        if isinstance(first, list):
            return list(first)
        if first == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
            return list(spec[1].get("options") or [])
    return []


class ComfyClient:
    def __init__(self, base_url: str | None = None, password: str | None = None):
        self.base = (base_url or pick_server()).rstrip("/")
        self.client_id = uuid.uuid4().hex
        self.headers = _headers(password)

    # -- health ---------------------------------------------------------
    def system_stats(self) -> dict:
        r = requests.get(f"{self.base}/system_stats", headers=self.headers, timeout=10)
        _check_auth(r, self.base)
        return r.json()

    def model_files(self, node: str, field: str) -> list[str]:
        r = requests.get(f"{self.base}/object_info/{node}", headers=self.headers, timeout=20)
        _check_auth(r, self.base)
        return combo_options(r.json(), node, field)

    # -- run --------------------------------------------------------------
    def upload_image(self, path: Path, mime: str = "image/png") -> str:
        try:
            return self._upload_image(path, mime)
        except (requests.ConnectionError, requests.Timeout) as e:
            raise _unreachable(self.base) from e

    def _upload_image(self, path: Path, mime: str = "image/png") -> str:
        for attempt in range(3):  # a pod that is still starting up answers 500/502 for a moment
            with open(path, "rb") as f:
                r = requests.post(
                    f"{self.base}/upload/image",
                    files={"image": (f"{uuid.uuid4().hex[:8]}_{path.name}", f, mime)},
                    data={"overwrite": "true", "type": "input"},
                    headers=self.headers,
                    timeout=120,
                )
            _check_auth(r, self.base)
            if r.status_code < 500 or attempt == 2:
                break
            time.sleep(10)
        if r.status_code >= 500:
            raise ComfyError(
                f"ComfyUI on the pod could not save the picture we sent it (error {r.status_code}). This usually "
                "means the pod's disk is full or ComfyUI is broken. In the pod's terminal run: df -h /workspace ; "
                "du -sh /workspace/* . If the disk is full, free space; otherwise restart the pod. Then press Retry.")
        if r.status_code != 200:
            raise ComfyError(f"Upload failed: {r.status_code} {r.text[:300]}")
        j = r.json()
        return f"{j['subfolder']}/{j['name']}" if j.get("subfolder") else j["name"]

    def queue(self, graph: dict) -> str:
        r = requests.post(
            f"{self.base}/prompt",
            json={"prompt": graph, "client_id": self.client_id},
            headers=self.headers,
            timeout=60,
        )
        _check_auth(r, self.base)
        if r.status_code != 200:
            raise ComfyError(_explain_error(r))
        return r.json()["prompt_id"]

    def interrupt(self, clear_queue: bool = False) -> None:
        """Stop what ComfyUI is running now (and, optionally, everything waiting in its queue)."""
        if clear_queue:
            requests.post(f"{self.base}/queue", json={"clear": True}, headers=self.headers, timeout=30)
        requests.post(f"{self.base}/interrupt", headers=self.headers, timeout=30)

    def _queue_state(self, prompt_id: str) -> str:
        """"running", "waiting N" (jobs ahead of it), "gone" (not queued any more) or "" (unknown)."""
        try:
            r = requests.get(f"{self.base}/queue", headers=self.headers, timeout=30)
            q = r.json() if r.status_code == 200 else None
        except (requests.RequestException, ValueError):
            return ""
        if not isinstance(q, dict):
            return ""
        running = [item[1] for item in q.get("queue_running", []) if len(item) > 1]
        if prompt_id in running:
            return "running"
        pending = sorted((item for item in q.get("queue_pending", []) if len(item) > 1), key=lambda i: i[0])
        ids = [item[1] for item in pending]
        if prompt_id in ids:
            return f"waiting {ids.index(prompt_id) + len(running)}"
        return "gone"

    def wait(self, prompt_id: str, timeout_s: int | None = None, on_tick=None) -> dict:
        timeout_s = timeout_s or get_settings().comfyui_timeout_s
        start = time.time()
        gone = 0
        last_check = 0.0
        state = ""
        while time.time() - start < timeout_s:
            r = requests.get(f"{self.base}/history/{prompt_id}", headers=self.headers, timeout=30)
            if r.status_code == 200 and prompt_id in (h := r.json()):
                entry = h[prompt_id]
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise ComfyError(_failure_text(status))
                if status.get("completed", True):
                    return entry.get("outputs", {})
            elif time.time() - last_check >= 10:
                # Not finished: is it still running or waiting on the server? If the server forgot it
                # (restarted, crashed, out of memory) stop now instead of waiting an hour on a paid GPU.
                last_check = time.time()
                state = self._queue_state(prompt_id)
                gone = gone + 1 if state == "gone" else 0
                if gone >= 3:
                    raise ComfyError(
                        "The GPU server dropped this job (ComfyUI probably restarted or ran out of memory). "
                        "Open the pod's ComfyUI log on RunPod to see why, then press Retry.")
            if on_tick:
                try:
                    on_tick(time.time() - start, state)
                except TypeError:
                    on_tick(time.time() - start)
            time.sleep(2)
        try:  # free the pod for the next job instead of leaving the stuck one running
            requests.post(f"{self.base}/interrupt", headers=self.headers, timeout=15)
        except requests.RequestException:
            pass
        raise ComfyError(
            f"The pod did not finish this in {timeout_s // 60} minutes, so it was stopped. The pod is probably "
            "stuck (often its disk is full or ComfyUI froze). On RunPod open the pod, press Connect, open "
            "ComfyUI and look at its log; if it is frozen, restart the pod, then press Retry.")

    def download_outputs(self, outputs: dict, node_id: str | None = None) -> list[tuple[str, bytes]]:
        files: list[tuple[str, bytes]] = []
        for nid, out in outputs.items():
            if node_id and nid != node_id:
                continue
            for key in ("images", "videos", "gifs", "video", "audio"):
                for item in out.get(key, []) or []:
                    if not isinstance(item, dict) or "filename" not in item:
                        continue
                    r = requests.get(
                        f"{self.base}/view",
                        params={
                            "filename": item["filename"],
                            "subfolder": item.get("subfolder", ""),
                            "type": item.get("type", "output"),
                        },
                        headers=self.headers,
                        timeout=600,
                    )
                    r.raise_for_status()
                    files.append((item["filename"], r.content))
        return files

    def run(self, graph: dict, output_node: str, on_tick=None, timeout_s: int | None = None) -> list[tuple[str, bytes]]:
        try:
            pid = self.queue(graph)
            outputs = self.wait(pid, timeout_s=timeout_s, on_tick=on_tick)
            files = self.download_outputs(outputs, output_node)
        except (requests.ConnectionError, requests.Timeout) as e:
            raise _unreachable(self.base) from e
        if not files:
            raise ComfyError("ComfyUI finished but returned no files")
        return files


def _failure_text(status: dict) -> str:
    """A readable reason from ComfyUI's history status (it is sometimes empty)."""
    msgs = status.get("messages", []) or []
    kinds = [m[0] for m in msgs if isinstance(m, (list, tuple)) and m]
    if "execution_interrupted" in kinds:
        return "The GPU job was stopped (Stop button, or another program interrupted ComfyUI). Press Retry."
    for m in msgs:
        if isinstance(m, (list, tuple)) and len(m) > 1 and m[0] == "execution_error":
            e = m[1] or {}
            text = (e.get("exception_message") or "").strip()
            node = f" in node {e.get('node_type')}" if e.get("node_type") else ""
            kind = e.get("exception_type") or "error"
            if "out of memory" in text.lower() or "OutOfMemory" in kind:
                return ("The GPU ran out of memory. Stop other jobs on the pod (voices, training) and press Retry; "
                        "if it keeps happening, untick HD clips in Settings.")
            return f"ComfyUI failed{node}: {text or kind}"
    return ("ComfyUI failed without a reason (often the pod ran out of memory or ComfyUI restarted). "
            "Press Retry; if it fails again, open the pod's ComfyUI log on RunPod.")


def _explain_error(r: requests.Response) -> str:
    try:
        j = r.json()
    except Exception:
        return f"ComfyUI rejected the job: HTTP {r.status_code} {r.text[:300]}"
    parts = [j.get("error", {}).get("message", "")]
    for nid, ne in (j.get("node_errors") or {}).items():
        for e in ne.get("errors", []):
            parts.append(f"node {nid} ({ne.get('class_type')}): {e.get('message')} {e.get('details', '')}")
    text = "; ".join(p for p in parts if p)
    if "not in list" in text or "value_not_in_list" in text:
        text += " — a model file is probably missing on the ComfyUI server. Run comfyui/download_models.sh there."
    return "ComfyUI rejected the job: " + text
