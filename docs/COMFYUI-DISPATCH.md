# ComfyUI dispatch orchestration

`kytran_system_operations/services/comfyui_dispatch.py` routes image-generation
jobs across the fleet's ComfyUI instances by capability, load and checkpoint
availability, with ordered fallback when a node fails.

## Live fleet (verified 2026-12-22)

| Node | Mesh URL | GPU | VRAM | Tier | Notable checkpoints |
|------|----------|-----|------|------|---------------------|
| Daystrom (`100.64.0.7`) | `http://100.64.0.7:8188` | TITAN X (Pascal) | 12 GB | mid | SDXL family + SD15 |
| Defiant / 246 (`100.64.0.3`) | `http://100.64.0.3:8188` | RTX 3070 | 8 GB | base | SDXL family + SD15 |
| USS-245 (`100.64.0.6`) | `http://100.64.0.6:8188` | RTX 3050 Laptop | 4 GB | cpu | SD15 only |

Tiers follow the platform `GPU_TIERS` convention (high >= 24 GB, mid >= 10 GB,
base >= 6 GB, cpu below that). Degraded variants satisfy their base feature:
`sd15_slow` counts as `sd15`, `sdxl_single` counts as `sdxl`.

## How routing works

1. **Discover** every node live: `/system_stats` (GPU + VRAM), `/object_info`
   (checkpoints), `/queue` (load). Unreachable nodes are skipped, never fatal.
2. **Filter** to nodes whose tier supports the operation and that carry the
   requested checkpoint (if one is pinned).
3. **Rank** by least queue load, then most free VRAM, then largest card.
4. **Execute** the job; on submit failure, timeout or download failure, fall
   back to the next ranked node.

## CLI

```bash
python3 -m kytran_system_operations.services.comfyui_dispatch --inventory

python3 -m kytran_system_operations.services.comfyui_dispatch \
    --prompt "a lighthouse at dusk" --width 512 --height 512 --steps 8

# SDXL on a 12 GB card with a specific checkpoint
python3 -m kytran_system_operations.services.comfyui_dispatch \
    --prompt "neon space station" --operation image_sdxl \
    --checkpoint sdxl_turbo.safetensors --width 768 --height 768 --steps 4 --cfg 1.5
```

Env knobs:

| Variable | Default | Meaning |
|----------|---------|---------|
| `COMFYUI_NODES` | fleet defaults above | `name@url` comma list |
| `COMFYUI_OUTPUT_DIR` | `comfyui_out` | where generated PNGs are saved |
| `COMFYUI_TIMEOUT` | `180` | seconds to wait for one job |

## Verified runs

- SD15 512x512, 8 steps -> Daystrom in 12.3 s
- SDXL turbo 768x768, 4 steps -> Daystrom in 66.6 s
- 13 unit tests (faked nodes, no network) pass.

## Integration notes (platform media_studio)

`platform_v2/tools/media_studio/services/comfyui_manager.py` currently ranks
fleet nodes by VRAM only (`rank_nodes_for_operation`) from the `remote_nodes`
table, and `comfyui_execution_service.py` runs the job on the selected node.
Two deltas this module offers when imported there:

1. **Queue-aware ranking** - add live `/queue` depth to the sort key so a busy
   12 GB card does not win over an idle 8 GB card.
2. **Cross-node failover** - retry the next ranked capable node when a job
   fails or times out, instead of surfacing the error.

The module is dependency-light (stdlib + requests) so media_studio can import
it without changes to KSO's own runtime.
