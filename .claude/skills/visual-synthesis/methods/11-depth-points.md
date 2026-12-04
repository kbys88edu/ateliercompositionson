# 11 Audio-reactive depth map to point cloud

ONE image + its depth map become a 3D-ish point cloud of fine white grains; layers of noise displacement react to kick and snare, so the subject breathes, frays and sheds dust on the beat.
Script: `scripts/depth_points.py` · Source: den_hoelscher (TD network screenshots).

## TD network (tutorial) → flags
| Step | TD | Flag |
|---|---|---|
| 1 Depth in | Movie File In (depth_map_upscaled) → Level | `--depth map.png`, `--depth-black`, `--depth-gamma`, `--invert-depth` |
| 2 Mask | Threshold TOP → Multiply (image × mask) → RGB Key | `--threshold 0.08` |
| 3 Points | TOP to POP → Transform | one point per pixel of a `--grid 720`-wide image, z = depth × `--relief 0.9` |
| 4 Audio | Audio File In → Audio Analysis (kick, snare) → Select → Lag → Math | `--audio song.mp3` (`vslib.audio_bands`), or `--bpm 120` synthetic beat |
| 5 Noise layer 1 | Noise POP, amplitude ← kick | `--noise 0.006 --kick-gain 0.05 --noise-freq 6` |
| 6 Noise layers 2, 3 | Delete POP (random subsets) → their own Noise | dust `--dust 0.25 --dust-gain 0.12` (snare), scatter `--scatter 0.04 --scatter-dist 0.6 --wind` |
| 7 Render | Merge → Geo (point sprite) → Render → Level → Bloom → Lum Blur | `render_particles_3d` (`--dof --fog`), `--exposure 1 --bloom 0.9 --gain 0.8` |

Audio is copied into the mp4 when `--audio` is given.

## Getting a depth map
The tutorial uses one image + a depth map made elsewhere. Any monocular depth estimator works (Depth Anything / MiDaS, the Blender TrueDepth add-on, a Kinect / iPhone LiDAR for live). White = near (use `--invert-depth` otherwise). `--depth luma` falls back to blurred luminance — only acceptable for bright-subject-on-dark photos. Video input + matching depth video = one depth frame per frame (the script currently reads the first frame of a still; extend the loop if you need per-frame depth).

## Tuning
- Calmer breathing: `--kick-gain 0.02`. Explosive hits: `--kick-gain 0.12 --dust-gain 0.25`.
- More dissolve: `--scatter 0.12 --scatter-dist 1`.
- Colour photo instead of mono: `--color image`.
- ~1 s/frame at 540×676 (≈130k points × ssaa 2).

## Detail
- Grid 1000 points across, log-normal grain brightness, all noise layers have 3 harmonics (`vslib.fine_noise`), plus a micro-shiver layer (high frequency, half the base amplitude) on every point.
