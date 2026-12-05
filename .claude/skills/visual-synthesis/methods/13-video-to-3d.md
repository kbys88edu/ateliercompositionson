# 13 Video / photo to 3D point cloud (solved camera, fly-through, cyber HUD)

Every frame of a clip (or one photo) becomes a coloured 3D point cloud standing on a grid floor.
- The shot opens on the exact source view, so it still looks like the original video.
- The camera then pulls back to show the scene as a diorama, with the source camera's frustum drawn in.
- Next it dives in (突入), locks on to the subject and orbits it.
- HUD "noise" layers and synthesised sound effects are timed to these events.

Script: `scripts/video_to_3d.py` · Source: a "CG-free hacking-style video" reel. Its workflow is photo → Depth Anything → camera solve (FOV 78.8°, pitch 28.2°) → Blender point cloud → layered HUD → Python SFX timeline.

## Tutorial steps → flags
| Step | Tutorial | Code |
|---|---|---|
| 1 元の映像 (source) | the photo | `--input photo.jpg` or `clip.mp4`. Video stays live: frame *i* becomes cloud *i* |
| 2 写真を奥行きデータにする (photo → depth) | Depth Anything | `vslib.DepthAnything` (ViT-S ONNX, CPU ~0.5 s/frame). Disparity is temporally smoothed (`--depth-smooth`) and cached (`--depth-cache x.npz`). Alternatives: `--depth luma`, or `--depth d.png` / `d.mp4` with white = near |
| 3 正しい位置関係を解析する (solve positions) | FOV / pitch analysis | Back-projection with `--src-fov`, then a RANSAC floor plane over the farthest `--plane-pct` % of pixels. Prints the solved pitch and camera height and shows them in the HUD |
| 4 Blender の 3D に (into 3D) | point cloud, grid, camera | Point cloud with the floor at y = 0 (`--grid 720` points across), grid floor (`--floor-grid`, `--grid-step`), source frustum (`--frustum`), look-at camera on `--path reveal\|orbit\|source` (`--pull --yaw --rise --dive --fov --shake`) |
| 5 賑やかしを重ねて質感 (texture layers) | HUD, tint, glow | `--palette cyber\|amber\|mono\|source --tint`. The subject (nearest `--subject-pct`) keeps its true colour. Also: floor dust (`--floor-dust`), scan rings, lock-on box with label, glitch / RGB split (`--glitch`), `--dof`, `--bloom`, `--grain`, `--hud 0/1` |
| 6 音は絵の出来事に合わせる (sound follows the picture) | timeline 突入 / 走査 / ロック / 移動音 / 巻き戻し | Event list with defaults from the camera keys, or `--events "scan@1.2,rush@2.5,lock@3.4,move@2.0"`. Rewind time remap: `--rewind-at 0.8 --rewind-len 0.45`. Synthesised SFX per event (`--sfx`), mixed over the clip's own sound (`--src-audio`) |

Debug stages: `--show depth` (disparity video) and `--show points` (1-px points, no surfel growth). A still from any point on the path: `--out x.png --at 0.4`.

## Notes
- **Scale is relative.** Depth Anything gives affine-invariant disparity. `--near` / `--far` set how deep the scene is. Raise `--far` for streets and landscapes, and lower it for table-top close-ups.
- **The floor must be the far part of the picture.** That holds for street shots and objects over a table or floor. For a wall background use `--plane none`, so the grid goes under the lowest points.
- **Holes are expected.** The holes behind foreground objects ("projection shadows") are the authentic look of single-view 3D. `--edge-cut` removes the smeared "flying pixels" at depth jumps, and `--edge-keep` keeps a few as streaks, like the tutorial.
- **Point look vs. solid.** `--point-size 0.6` leaves gaps, so close-ups read as points; `1.2` gives a solid surface.
- **Memory.** Each process holds all frames and depth (~1.5 GB for 8 s at grid 720). Run at most 2 in parallel on a 16 GB box.
- **Speed.** Depth takes ~0.4 s/frame once (cached). The render takes ~3 s/frame at 1080×1350 with ssaa 2 and 640k points.
- **TouchDesigner.** Use a depth camera, or Depth Anything as a TOP (e.g. through a Script TOP or the TDDepthAnything component). Then TOP to POP → Point Transform, a Camera COMP with keyframes (Animation COMP), Grid SOP for the floor, a Text / Rectangle TOP HUD composited over the render, and an Audio File In with the SFX timeline in a Timer CHOP.
