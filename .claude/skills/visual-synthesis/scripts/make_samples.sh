#!/usr/bin/env bash
# Render one short sample video (+ poster frame) for every method into ../samples/.
# Usage: bash scripts/make_samples.sh [WxH] [seconds] [parallel jobs]
#   bash scripts/make_samples.sh                 # 540x676, 4 s, 3 jobs  (~15-25 min on 4 CPU cores)
#   bash scripts/make_samples.sh 1080x1350 6 2   # full size
# Inputs: uses IMG / CLIP env vars if set, otherwise builds procedural test inputs (no assets needed).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/../samples"
SIZE="${1:-540x676}"; SEC="${2:-4}"; JOBS="${3:-3}"
mkdir -p "$OUT"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT

IMG="${IMG:-}"
if [ -z "$IMG" ]; then                      # procedural photo-like test image
  ffmpeg -v error -y -f lavfi -i "mandelbrot=s=960x720:start_scale=1.2:end_scale=0.6" -frames:v 1 "$TMP/img.png"
  IMG="$TMP/img.png"
fi
CLIP="${CLIP:-}"
if [ -z "$CLIP" ]; then                     # moving footage for datamosh (needs motion)
  ffmpeg -v error -y -f lavfi -i "testsrc2=s=640x360:d=$SEC:r=30" -vf "rotate=t*0.6:c=black" "$TMP/clip.mp4"
  CLIP="$TMP/clip.mp4"
fi
python3 "$HERE/texture_lookup_points.py" --input "$IMG" --out "$TMP/x.png" --size 320x240 --ply "$TMP/cloud.ply" >/dev/null 2>&1

S="$HERE"
cat > "$TMP/jobs.txt" <<JOBS
python3 $S/glossy_surface.py --out $OUT/04-glossy-surface.mp4 --size $SIZE --seconds $SEC --quality 1.5
python3 $S/wavy_particles.py --out $OUT/07-wavy-particles.mp4 --size $SIZE --seconds $SEC --particles 400000 --streak 3
python3 $S/living_grass.py --out $OUT/03-living-grass.mp4 --size $SIZE --seconds $SEC
python3 $S/curl_noise_particles.py --input $IMG --out $OUT/02-curl-noise.mp4 --size $SIZE --seconds $SEC --points 80000 --wind 0.2,0.04,0 --gust 0.5 --soft 0.8
python3 $S/text_sweep.py --out $OUT/08-text-sweep.mp4 --size $SIZE --seconds $SEC --sweep-start 0.4 --sweep-time 2.4
python3 $S/texture_lookup_points.py --input $IMG --out $OUT/01-texture-lookup.mp4 --size $SIZE --frames $(python3 -c "print(int($SEC*30))") --orbit 40 --displace luma+wave
python3 $S/point_cloud_lines.py --ply $TMP/cloud.ply --out $OUT/06-point-cloud-lines.mp4 --size $SIZE --seconds $SEC --mono
python3 $S/datamosh.py --input $CLIP --out $OUT/05-datamosh.mp4 --mosh-at 0 --block 16
python3 $S/fluid_marble.py --out $OUT/09-fluid-marble.mp4 --size $SIZE --seconds $SEC
python3 $S/fluid_paint.py --out $OUT/10-fluid-paint.mp4 --size $SIZE --seconds $SEC
python3 $S/depth_points.py --out $OUT/11-depth-points.mp4 --size $SIZE --seconds $SEC
python3 $S/gravity_cells.py --out $OUT/12-gravity-cells.mp4 --size $SIZE --seconds $SEC
python3 $S/prism_sparkle.py --input $IMG --out $OUT/14-prism-sparkle.mp4 --size $SIZE --seconds $SEC --spectral 5
python3 $S/video_to_3d.py --input $IMG --out $OUT/13-video-to-3d.mp4 --size $SIZE --seconds $SEC --grid 480
JOBS
# heaviest first so the parallel run finishes sooner (09 and 10 are the slow new ones: move them up if needed)
xargs -P "$JOBS" -I{} bash -c '{} 2>&1 | grep -E "wrote|Error|Traceback" || true' < "$TMP/jobs.txt"

for f in "$OUT"/*.mp4; do                   # shrink for the repo (renders are crf 18)
  ffmpeg -v error -y -i "$f" -c:v libx264 -pix_fmt yuv420p -crf 28 -preset slow -movflags +faststart -an "$TMP/c.mp4" && mv "$TMP/c.mp4" "$f"
done
for f in "$OUT"/*.mp4; do                   # poster frame (middle) for previews
  d=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$f")
  ffmpeg -v error -y -ss "$(python3 -c "print($d/2)")" -i "$f" -frames:v 1 "${f%.mp4}.jpg"
done
ls -la "$OUT"
