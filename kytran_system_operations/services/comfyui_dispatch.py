"""ComfyUI dispatch orchestration for the ARCHIE fleet.

Routes image-generation jobs to ComfyUI nodes by capability (VRAM tier),
prefers the least-loaded capable node, and falls back across nodes on
failure. Node inventory is discovered live (system_stats + object_info),
so nodes can come and go without config edits.

Env:
    COMFYUI_NODES        comma list of name@url (default: fleet defaults below)
    COMFYUI_OUTPUT_DIR   where generated images are saved (default ./comfyui_out)
    COMFYUI_TIMEOUT      seconds to wait for a job (default 180)

Node hardware tiers follow the platform's GPU_TIERS convention:
    high  >= 24 GB    sdxl, animatediff_sdxl, ip_adapter, instantid
    mid   >= 10 GB    sdxl, animatediff_sd15, ip_adapter, instantid
    base  >=  6 GB    sd15, sdxl_single, animatediff_sd15, ip_adapter_tight
    cpu   <   6 GB    sd15_slow, tts

Usage (CLI):
    python3 comfyui_dispatch.py --prompt "a lighthouse at dusk" --width 512 --height 512
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Optional

import requests

# ---------------------------------------------------------------------------
# Node registry
# ---------------------------------------------------------------------------
DEFAULT_NODES = "daystrom@http://100.64.0.7:8188,defiant246@http://100.64.0.3:8188,uss245@http://100.64.0.6:8188"

GPU_TIER_MIN_VRAM_MB = {"high": 24576, "mid": 10240, "base": 6144, "cpu": 0}

TIER_FEATURES = {
    "high": {"sd15", "sdxl", "animatediff_sd15", "animatediff_sdxl", "ip_adapter", "instantid"},
    "mid": {"sd15", "sdxl", "animatediff_sd15", "ip_adapter", "instantid"},
    "base": {"sd15", "sdxl_single", "animatediff_sd15", "ip_adapter_tight"},
    "cpu": {"sd15_slow", "tts"},
}

OPERATION_FEATURES = {
    "image_sd15": "sd15",
    "image_sdxl": "sdxl",
    "animatediff_sd15": "animatediff_sd15",
    "animatediff_sdxl": "animatediff_sdxl",
    "ip_adapter": "ip_adapter",
    "instantid": "instantid",
}

TIMEOUT_S = int(os.environ.get("COMFYUI_TIMEOUT", "180"))
OUTPUT_DIR = os.environ.get("COMFYUI_OUTPUT_DIR", "comfyui_out")


def _vram_tier(vram_mb: int) -> str:
    for tier, minimum in GPU_TIER_MIN_VRAM_MB.items():
        if vram_mb >= minimum:
            return tier
    return "cpu"


def _node_specs() -> list[tuple[str, str]]:
    """Parse COMFYUI_NODES ("name@url,name@url")."""
    raw = os.environ.get("COMFYUI_NODES", DEFAULT_NODES)
    specs = []
    for item in raw.split(","):
        item = item.strip()
        if not item or "@" not in item:
            continue
        name, url = item.split("@", 1)
        specs.append((name.strip(), url.strip().rstrip("/")))
    return specs


# ---------------------------------------------------------------------------
# Node inventory (live discovery)
# ---------------------------------------------------------------------------
@dataclass
class ComfyNode:
    name: str
    url: str
    online: bool = False
    vram_total_mb: int = 0
    vram_free_mb: int = 0
    gpu_name: str = ""
    tier: str = "cpu"
    checkpoints: list[str] = field(default_factory=list)
    queue_running: int = 0
    queue_pending: int = 0

    @property
    def load(self) -> int:
        return self.queue_running + self.queue_pending

    def features(self) -> set[str]:
        return TIER_FEATURES.get(self.tier, set())

    def has_checkpoint(self, name: Optional[str]) -> bool:
        return name is None or name in self.checkpoints

    def first_checkpoint(self, prefer_xl: bool = False) -> Optional[str]:
        if not self.checkpoints:
            return None
        if prefer_xl:
            for c in self.checkpoints:
                if "xl" in c.lower():
                    return c
        for c in self.checkpoints:
            if "xl" not in c.lower():
                return c
        return self.checkpoints[0]

    def is_sdxl_checkpoint(self, ckpt: str) -> bool:
        return "xl" in ckpt.lower()


def _get_json(url: str, timeout: int = 6) -> Optional[dict]:
    try:
        r = requests.get(url, timeout=timeout)
        if r.ok:
            return r.json()
    except Exception:  # noqa: BLE001 - node outage must not raise
        return None
    return None


def probe_node(name: str, url: str) -> ComfyNode:
    """Read a node's live state: GPU, VRAM, checkpoints, queue depth."""
    node = ComfyNode(name=name, url=url)
    stats = _get_json(f"{url}/system_stats")
    if not stats:
        return node
    node.online = True
    devices = stats.get("devices") or []
    if devices:
        dev = devices[0]
        node.gpu_name = dev.get("name", "")
        node.vram_total_mb = int(dev.get("vram_total") or 0) // (1024 * 1024)
        node.vram_free_mb = int(dev.get("vram_free") or 0) // (1024 * 1024)
    node.tier = _vram_tier(node.vram_total_mb)
    ckpt_info = _get_json(f"{url}/object_info/CheckpointLoaderSimple", timeout=10)
    try:
        node.checkpoints = list(
            ckpt_info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
        )
    except (KeyError, TypeError):
        node.checkpoints = []
    queue = _get_json(f"{url}/queue")
    if queue:
        node.queue_running = len(queue.get("queue_running") or [])
        node.queue_pending = len(queue.get("queue_pending") or [])
    return node


def inventory() -> list[ComfyNode]:
    return [probe_node(name, url) for name, url in _node_specs()]


def _satisfies(features: set[str], required: str) -> bool:
    """A tier satisfies a feature when it has it directly or a degraded variant
    (sd15_slow on cpu tier, sdxl_single on base tier)."""
    return (required in features
            or f"{required}_slow" in features
            or f"{required}_single" in features)


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------
def pick_nodes(operation: str, checkpoint: Optional[str] = None) -> list[ComfyNode]:
    """Return capable online nodes, best first (least loaded, most free VRAM)."""
    required = OPERATION_FEATURES.get(operation, "sd15")
    candidates = []
    for node in inventory():
        if not node.online:
            continue
        if not _satisfies(node.features(), required):
            continue
        if checkpoint is not None and not node.has_checkpoint(checkpoint):
            continue
        if not node.checkpoints:
            continue
        candidates.append(node)
    # Least loaded first, then most free VRAM, then larger card for big jobs
    candidates.sort(key=lambda n: (n.load, -n.vram_free_mb, -n.vram_total_mb))
    return candidates


# ---------------------------------------------------------------------------
# Workflow builders (ComfyUI API format)
# ---------------------------------------------------------------------------
def build_txt2img(checkpoint: str, prompt: str, negative: str = "",
                  width: int = 512, height: int = 512, steps: int = 20,
                  cfg: float = 7.0, seed: int = 0, sampler: str = "euler",
                  batch: int = 1) -> dict:
    """Standard SD15/SDXL txt2img graph in ComfyUI API format."""
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage",
              "inputs": {"width": width, "height": height, "batch_size": batch}},
        "5": {"class_type": "KSampler",
              "inputs": {"seed": seed, "steps": steps, "cfg": cfg,
                         "sampler_name": sampler, "scheduler": "normal",
                         "denoise": 1.0, "model": ["1", 0],
                         "positive": ["2", 0], "negative": ["3", 0],
                         "latent_image": ["4", 0]}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage",
              "inputs": {"filename_prefix": "archie_dispatch", "images": ["6", 0]}},
    }


# ---------------------------------------------------------------------------
# Job execution
# ---------------------------------------------------------------------------
def _submit(node: ComfyNode, workflow: dict) -> Optional[str]:
    try:
        r = requests.post(f"{node.url}/prompt", json={"prompt": workflow}, timeout=15)
        if not r.ok:
            return None
        return r.json().get("prompt_id")
    except Exception:  # noqa: BLE001
        return None


def _wait(node: ComfyNode, prompt_id: str, timeout: int = TIMEOUT_S) -> Optional[list[dict]]:
    """Poll /history until the job completes; return its image refs."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        hist = _get_json(f"{node.url}/history/{prompt_id}")
        if hist and prompt_id in hist:
            entry = hist[prompt_id]
            outputs = entry.get("outputs") or {}
            images = []
            for out in outputs.values():
                images.extend(out.get("images") or [])
            return images
        time.sleep(2)
    return None


def _download(node: ComfyNode, image: dict, out_dir: str) -> Optional[str]:
    query = urllib.parse.urlencode({
        "filename": image.get("filename", ""),
        "subfolder": image.get("subfolder", ""),
        "type": image.get("type", "output"),
    })
    try:
        r = requests.get(f"{node.url}/view?{query}", timeout=60)
        if not r.ok:
            return None
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, image.get("filename", f"img_{int(time.time())}.png"))
        with open(path, "wb") as fh:
            fh.write(r.content)
        return path
    except Exception:  # noqa: BLE001
        return None


def dispatch(prompt: str, negative: str = "", operation: str = "auto",
             checkpoint: Optional[str] = None, width: int = 512, height: int = 512,
             steps: int = 20, cfg: float = 7.0, seed: int = 0,
             out_dir: Optional[str] = None) -> dict:
    """Generate an image, routing to the best capable node with fallback.

    Returns {"ok": bool, "node": str, "files": [...], "attempts": [...], "error": str?}
    """
    out_dir = out_dir or OUTPUT_DIR
    attempts = []
    errors = []

    # Auto operation: high-res or XL checkpoint => sdxl; else sd15
    if operation == "auto":
        operation = "image_sdxl" if (width * height > 640 * 640 or (checkpoint and "xl" in checkpoint.lower())) else "image_sd15"

    nodes = pick_nodes(operation, checkpoint=checkpoint)
    if not nodes:
        return {"ok": False, "node": None, "files": [], "attempts": attempts,
                "error": f"no online node satisfies {operation} (checkpoint={checkpoint})"}

    for node in nodes:
        ckpt = checkpoint or node.first_checkpoint(
            prefer_xl=(operation == "image_sdxl"))
        if not ckpt:
            attempts.append({"node": node.name, "error": "no checkpoints"})
            continue
        workflow = build_txt2img(ckpt, prompt, negative, width, height, steps, cfg, seed)
        started = time.time()
        prompt_id = _submit(node, workflow)
        if not prompt_id:
            attempts.append({"node": node.name, "checkpoint": ckpt, "error": "submit failed"})
            errors.append(f"{node.name}: submit failed")
            continue
        images = _wait(node, prompt_id)
        elapsed = round(time.time() - started, 1)
        if not images:
            attempts.append({"node": node.name, "checkpoint": ckpt,
                             "error": f"timeout/no output after {elapsed}s"})
            errors.append(f"{node.name}: timeout")
            continue
        files = [p for p in (_download(node, img, out_dir) for img in images) if p]
        attempts.append({"node": node.name, "checkpoint": ckpt, "elapsed_s": elapsed,
                         "files": files})
        if files:
            return {"ok": True, "node": node.name, "checkpoint": ckpt,
                    "files": files, "attempts": attempts}
        errors.append(f"{node.name}: download failed")

    return {"ok": False, "node": None, "files": [], "attempts": attempts,
            "error": "; ".join(errors) or "all nodes failed"}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="ComfyUI dispatch orchestration")
    ap.add_argument("--prompt", default=None)
    ap.add_argument("--negative", default="")
    ap.add_argument("--operation", default="auto", choices=["auto", *OPERATION_FEATURES])
    ap.add_argument("--checkpoint", default=None)
    ap.add_argument("--width", type=int, default=512)
    ap.add_argument("--height", type=int, default=512)
    ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--cfg", type=float, default=7.0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--inventory", action="store_true", help="print node inventory and exit")
    args = ap.parse_args(argv)

    if args.inventory:
        for n in inventory():
            print(json.dumps({
                "name": n.name, "url": n.url, "online": n.online,
                "gpu": n.gpu_name, "tier": n.tier,
                "vram_total_mb": n.vram_total_mb, "vram_free_mb": n.vram_free_mb,
                "queue": {"running": n.queue_running, "pending": n.queue_pending},
                "checkpoints": n.checkpoints,
            }, indent=1))
        return 0

    if not args.prompt:
        ap.error("--prompt is required unless --inventory is used")

    result = dispatch(args.prompt, args.negative, args.operation, args.checkpoint,
                      args.width, args.height, args.steps, args.cfg, args.seed, args.out_dir)
    print(json.dumps(result, indent=1))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
