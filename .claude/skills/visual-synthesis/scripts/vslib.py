"""Shared helpers for visual-synthesis code-only renders (numpy + ffmpeg, CPU only).

Everything here mirrors a TouchDesigner concept so a method can be ported both ways:
  read_image / VideoReader  ~ Movie File In TOP
  sample_texture            ~ Lookup Texture POP / SOP (UV -> pixel color)
  Camera.project            ~ Camera COMP + Render TOP
  splat_points              ~ point-sprite render
  VideoWriter               ~ Movie File Out TOP
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".gif"}


def require_ffmpeg() -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise SystemExit("ffmpeg/ffprobe not found. Install ffmpeg (apt-get install -y ffmpeg).")


# ---------------------------------------------------------------- input
def read_image(path: str | Path) -> np.ndarray:
    """RGBA float32 in [0,1], shape (H, W, 4). Row 0 = top of image."""
    img = Image.open(path).convert("RGBA")
    return np.asarray(img, dtype=np.float32) / 255.0


def probe_video(path: str | Path) -> dict:
    require_ffmpeg()
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
         "-show_entries", "stream=width,height,r_frame_rate,nb_read_packets",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    num, den = (s["r_frame_rate"].split("/") + ["1"])[:2]
    return {"width": int(s["width"]), "height": int(s["height"]),
            "fps": float(num) / float(den or 1), "frames": int(s.get("nb_read_packets", 0))}


class VideoReader:
    """Decode frames as RGBA float32 at (width, height) via an ffmpeg pipe."""

    def __init__(self, path, width, height, fps=None):
        require_ffmpeg()
        self.w, self.h = width, height
        vf = f"scale={width}:{height}:flags=area"
        if fps:
            vf = f"fps={fps}," + vf
        self.proc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-i", str(path), "-vf", vf,
             "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)  # early stop -> no "Broken pipe" noise

    def __iter__(self):
        n = self.w * self.h * 4
        while True:
            buf = self.proc.stdout.read(n)
            if len(buf) < n:
                break
            yield np.frombuffer(buf, np.uint8).reshape(self.h, self.w, 4).astype(np.float32) / 255.0
        self.proc.wait()


def procedural_texture(w=512, h=512, t=0.0) -> np.ndarray:
    """Test texture when no input is given: colour bands + ripples (animated by t)."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    u, v = x / w, 1 - y / h
    r = 0.5 + 0.5 * np.sin(6.283 * (u * 2 + t * 0.2))
    g = 0.5 + 0.5 * np.sin(6.283 * (v * 3 - t * 0.15) + 1.3)
    d = np.hypot(u - 0.5, v - 0.5)
    b = 0.5 + 0.5 * np.cos(40 * d - t * 2.0)
    return np.dstack([r, g, b, np.ones_like(r)]).astype(np.float32)


# ---------------------------------------------------------------- sampling
def _extend(idx: np.ndarray, n: int, mode: str) -> np.ndarray:
    if mode == "repeat":
        return np.mod(idx, n)
    if mode == "mirror":
        m = np.mod(idx, 2 * n)
        return np.where(m >= n, 2 * n - 1 - m, m)
    return np.clip(idx, 0, n - 1)  # "hold" / clamp (also used for "zero", masked later)


def sample_texture(tex: np.ndarray, u: np.ndarray, v: np.ndarray, *, extend="hold",
                   interpolate=True, pixel_centered=True) -> np.ndarray:
    """Look up tex at normalized (u, v). v=0 is the BOTTOM of the image (TD convention).

    Returns (..., C). Equivalent of Lookup Texture with Lookup Index Unit = Normalized.
    """
    h, w = tex.shape[:2]
    if pixel_centered:
        x = u * w - 0.5
        y = (1.0 - v) * h - 0.5
    else:
        x = u * (w - 1)
        y = (1.0 - v) * (h - 1)
    if not interpolate:
        xi = _extend(np.rint(x).astype(np.int64), w, extend)
        yi = _extend(np.rint(y).astype(np.int64), h, extend)
        out = tex[yi, xi]
    else:
        x0 = np.floor(x).astype(np.int64)
        y0 = np.floor(y).astype(np.int64)
        fx = (x - x0)[..., None]
        fy = (y - y0)[..., None]
        xa, xb = _extend(x0, w, extend), _extend(x0 + 1, w, extend)
        ya, yb = _extend(y0, h, extend), _extend(y0 + 1, h, extend)
        top = tex[ya, xa] * (1 - fx) + tex[ya, xb] * fx
        bot = tex[yb, xa] * (1 - fx) + tex[yb, xb] * fx
        out = top * (1 - fy) + bot * fy
    if extend == "zero":
        outside = (u < 0) | (u > 1) | (v < 0) | (v > 1)
        out = np.where(outside[..., None], 0.0, out)
    return out


def remap(values: np.ndarray, from_lo, from_hi, to_lo, to_hi) -> np.ndarray:
    """From Low/High -> To Low/High per channel (the Range page of the TD node)."""
    from_lo, from_hi, to_lo, to_hi = (np.asarray(a, np.float32) for a in (from_lo, from_hi, to_lo, to_hi))
    return (values - from_lo) / np.maximum(from_hi - from_lo, 1e-8) * (to_hi - to_lo) + to_lo


def luminance(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


# ---------------------------------------------------------------- camera / render
class Camera:
    def __init__(self, width, height, fov_deg=40.0, distance=3.2, yaw_deg=0.0, pitch_deg=0.0):
        self.w, self.h = width, height
        self.f = 1.0 / math.tan(math.radians(fov_deg) / 2)
        self.distance = distance
        self.yaw, self.pitch = math.radians(yaw_deg), math.radians(pitch_deg)

    def rotate(self, v: np.ndarray) -> np.ndarray:
        """World -> view-space rotation (camera sits at (0,0,distance) looking down -z)."""
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        x, y, z = v[:, 0], v[:, 1], v[:, 2]
        x, z = cy * x + sy * z, -sy * x + cy * z
        y, z = cp * y - sp * z, sp * y + cp * z
        return np.stack([x, y, z], 1)

    def project(self, p: np.ndarray):
        """p: (N,3) world points (y up). Returns screen xy (N,2), depth (N,)."""
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        x, y, z = p[:, 0], p[:, 1], p[:, 2]
        x, z = cy * x + sy * z, -sy * x + cy * z           # yaw around Y
        y, z = cp * y - sp * z, sp * y + cp * z            # pitch around X
        depth = self.distance - z                          # camera looks down -z
        depth = np.maximum(depth, 1e-3)
        sx = self.w / 2 + (x / depth) * self.f * self.h / 2
        sy_ = self.h / 2 - (y / depth) * self.f * self.h / 2
        return np.stack([sx, sy_], 1), depth


def splat_points(xy, depth, rgba, width, height, *, mode="additive", point_size=1,
                 gain=1.0, background=(0, 0, 0), return_depth=False, normalize=True):
    """Rasterize points. mode='additive' (glowy, order-free) or 'opaque' (nearest point wins).

    Additive mode is density-normalized: gain=1 means "a pixel hit by the average number of
    points shows the average point colour", so exposure stays stable when grid size changes.
    """
    img = np.zeros((height, width, 3), np.float32)
    img[:] = background
    # point_size: scalar or per-point array (surfels whose footprint grows when close to camera)
    psz = np.maximum(1, np.asarray(point_size)).astype(np.int64)
    r = int(psz.max())
    offs = [(dx, dy) for dx in range(r) for dy in range(r)]
    shift = (psz - 1) // 2
    ix0 = np.floor(xy[:, 0]).astype(np.int64) - shift
    iy0 = np.floor(xy[:, 1]).astype(np.int64) - shift
    per_point = psz.ndim > 0 and psz.size > 1
    col = rgba[:, :3] * rgba[:, 3:4]
    if mode == "additive":
        acc = np.zeros(width * height * 3, np.float32)
        for dx, dy in offs:
            ix, iy = ix0 + dx, iy0 + dy
            ok = (ix >= 0) & (ix < width) & (iy >= 0) & (iy < height)
            if per_point:
                ok &= psz > max(dx, dy)
            lin = (iy[ok] * width + ix[ok])
            for c in range(3):
                acc[c::3] += np.bincount(lin, weights=col[ok, c], minlength=width * height)[: width * height]
        cnt = np.bincount((np.clip(iy0, 0, height - 1) * width + np.clip(ix0, 0, width - 1)),
                          minlength=width * height)
        mean_hits = (cnt[cnt > 0].mean() if (cnt > 0).any() else 1.0) if normalize else 1.0
        img += acc.reshape(height, width, 3) * (gain / mean_hits)
    else:
        order = np.argsort(depth, kind="stable")             # nearest first
        zbuf = np.full(width * height, np.inf, np.float32)
        flat = img.reshape(-1, 3)
        oix, oiy, oz = ix0[order], iy0[order], depth[order]
        ocol, oa = col[order] * gain, rgba[order, 3:4]
        osz = psz[order] if per_point else None
        subsets = {}
        for dx, dy in offs:
            m = max(dx, dy)
            if m not in subsets:                             # points big enough to reach this ring
                subsets[m] = np.flatnonzero(osz > m) if per_point else slice(None)
            sub = subsets[m]
            ix, iy = oix[sub] + dx, oiy[sub] + dy
            ok = (ix >= 0) & (ix < width) & (iy >= 0) & (iy < height)
            sel = (np.flatnonzero(ok) if isinstance(sub, slice) else sub[ok])
            lin = iy[ok] * width + ix[ok]
            uniq, first = np.unique(lin, return_index=True)  # first = nearest (sorted by depth)
            sel = sel[first]
            closer = oz[sel] < zbuf[uniq]                    # keep the nearest across offset passes
            u_, s_ = uniq[closer], sel[closer]
            flat[u_] = ocol[s_] + flat[u_] * (1 - oa[s_])
            zbuf[u_] = oz[s_]
    if return_depth:
        return img, (zbuf.reshape(height, width) if mode != "additive" else None)
    return img


def glow(img: np.ndarray, radius=6, strength=0.6) -> np.ndarray:
    """Cheap bloom: box blur (separable, via cumsum) added back on top."""
    if radius <= 0 or strength <= 0:
        return img
    def box(a, axis):
        k = 2 * radius + 1
        pad = [(0, 0)] * a.ndim
        pad[axis] = (radius + 1, radius)
        c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis)
        hi = np.take(c, np.arange(k, c.shape[axis]), axis=axis)
        lo = np.take(c, np.arange(0, c.shape[axis] - k), axis=axis)
        return (hi - lo) / k
    b = box(box(img, 0), 1)
    return img + b * strength


def fill_holes(img: np.ndarray, zbuf: np.ndarray, iters: int = 3):
    """Close surfel gaps: an empty pixel takes its nearest-depth neighbour (3x3), repeated `iters` times.

    Much cheaper than splatting huge points; pass the zbuf from splat_points(return_depth=True).
    """
    img, z = img.copy(), zbuf.copy()
    for _ in range(iters):
        empty = ~np.isfinite(z)
        if not empty.any():
            break
        best_z = np.full_like(z, np.inf)
        best = np.zeros_like(img)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                zs = np.roll(np.roll(z, dy, 0), dx, 1)
                take = zs < best_z
                best_z = np.where(take, zs, best_z)
                best = np.where(take[..., None], np.roll(np.roll(img, dy, 0), dx, 1), best)
        fill = empty & np.isfinite(best_z)
        img[fill] = best[fill]
        z[fill] = best_z[fill]
    return img, z


def box_blur(img: np.ndarray, radius: int) -> np.ndarray:
    return glow(img, radius, 1.0) - img if radius > 0 else img


def depth_of_field(img, zbuf, focus=None, near_range=0.6, max_radius=8, levels=4):
    """~ Luma Blur TOP driven by a depth ramp: blur grows with |depth - focus|.

    focus=None -> median depth of covered pixels. Empty pixels count as far.
    """
    z = np.where(np.isfinite(zbuf), zbuf, np.nanmax(np.where(np.isfinite(zbuf), zbuf, np.nan)) * 1.5)
    if focus is None:
        focus = float(np.median(zbuf[np.isfinite(zbuf)]))
    coc = np.clip(np.abs(z - focus) / max(near_range, 1e-6), 0, 1)        # circle of confusion 0..1
    out = img.copy()
    prev = img
    for lv in range(1, levels + 1):
        r = max(1, int(round(max_radius * lv / levels)))
        blurred = box_blur(img, r)
        w = np.clip(coc * levels - (lv - 1), 0, 1)[..., None]
        out = out * (1 - w) + blurred * w
        prev = blurred
    return out


def level(img, black=0.0, gamma=1.0, contrast=1.0, brightness=1.0):
    """~ Level TOP: black level, gamma, contrast (around 0.5), brightness."""
    x = np.clip((img - black) / max(1 - black, 1e-6), 0, None)
    x = x ** (1.0 / gamma)
    x = (x - 0.5) * contrast + 0.5
    return np.clip(x * brightness, 0, None)


def ramp(t: np.ndarray, stops) -> np.ndarray:
    """~ Ramp TOP + Lookup Texture by index: stops = [(pos, (r,g,b)), ...] sorted by pos."""
    pos = np.array([s[0] for s in stops], np.float32)
    cols = np.array([s[1] for s in stops], np.float32)
    t = np.clip(t, pos[0], pos[-1])
    return np.stack([np.interp(t, pos, cols[:, c]) for c in range(3)], -1).astype(np.float32)


def to_uint8(img: np.ndarray) -> np.ndarray:
    return (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)


def downsample(img: np.ndarray, factor: int) -> np.ndarray:
    if factor <= 1:
        return img
    h, w = img.shape[0] // factor, img.shape[1] // factor
    return img[: h * factor, : w * factor].reshape(h, factor, w, factor, -1).mean((1, 3))


class VideoWriter:
    """H.264 mp4 (yuv420p, plays everywhere incl. Instagram) through an ffmpeg pipe."""

    def __init__(self, path, width, height, fps=30, crf=18, audio_from=None):
        require_ffmpeg()
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{width}x{height}", "-r", str(fps), "-i", "-"]
        if audio_from:
            cmd += ["-i", str(audio_from), "-map", "0:v", "-map", "1:a?", "-c:a", "aac", "-shortest"]
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(crf),
                "-preset", "medium", "-movflags", "+faststart", str(path)]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def write(self, rgb_u8: np.ndarray):
        self.proc.stdin.write(np.ascontiguousarray(rgb_u8).tobytes())

    def close(self):
        self.proc.stdin.close()
        if self.proc.wait() != 0:
            raise SystemExit("ffmpeg encode failed")


def write_ply(path, xyz: np.ndarray, rgb: np.ndarray) -> None:
    """ASCII-free binary PLY point cloud (opens in Blender, MeshLab, TouchDesigner Point File In)."""
    n = len(xyz)
    header = ("ply\nformat binary_little_endian 1.0\n"
              f"element vertex {n}\nproperty float x\nproperty float y\nproperty float z\n"
              "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n")
    rec = np.zeros(n, dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
                             ("r", "u1"), ("g", "u1"), ("b", "u1")])
    rec["x"], rec["y"], rec["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    c = to_uint8(rgb[:, :3])
    rec["r"], rec["g"], rec["b"] = c[:, 0], c[:, 1], c[:, 2]
    with open(path, "wb") as fh:
        fh.write(header.encode("ascii"))
        fh.write(rec.tobytes())


# ---------------------------------------------------------------- noise fields
class Perlin3:
    """Vectorized improved Perlin noise (Ken Perlin 2002) for N points. ~Noise TOP/POP 'Perlin 3D'."""

    _G = np.array([[1, 1, 0], [-1, 1, 0], [1, -1, 0], [-1, -1, 0], [1, 0, 1], [-1, 0, 1],
                   [1, 0, -1], [-1, 0, -1], [0, 1, 1], [0, -1, 1], [0, 1, -1], [0, -1, -1]], np.float32)

    def __init__(self, seed=0):
        p = np.random.default_rng(seed).permutation(256)
        self.p = np.concatenate([p, p]).astype(np.int64)

    @staticmethod
    def _fade(t):
        return t * t * t * (t * (t * 6 - 15) + 10)

    def __call__(self, x, y, z):
        xi, yi, zi = (np.floor(c).astype(np.int64) for c in (x, y, z))
        xf, yf, zf = x - xi, y - yi, z - zi
        xi, yi, zi = xi & 255, yi & 255, zi & 255
        u, v, w = self._fade(xf), self._fade(yf), self._fade(zf)
        p, G = self.p, self._G

        def grad(h, dx, dy, dz):
            g = G[h % 12]
            return g[..., 0] * dx + g[..., 1] * dy + g[..., 2] * dz

        a, b = p[xi] + yi, p[xi + 1] + yi
        aa, ab, ba, bb = p[a] + zi, p[a + 1] + zi, p[b] + zi, p[b + 1] + zi
        lerp = lambda t, m, n: m + t * (n - m)  # noqa: E731
        x1 = lerp(u, grad(p[aa], xf, yf, zf), grad(p[ba], xf - 1, yf, zf))
        x2 = lerp(u, grad(p[ab], xf, yf - 1, zf), grad(p[bb], xf - 1, yf - 1, zf))
        x3 = lerp(u, grad(p[aa + 1], xf, yf, zf - 1), grad(p[ba + 1], xf - 1, yf, zf - 1))
        x4 = lerp(u, grad(p[ab + 1], xf, yf - 1, zf - 1), grad(p[bb + 1], xf - 1, yf - 1, zf - 1))
        return lerp(w, lerp(v, x1, x2), lerp(v, x3, x4))


class CurlField:
    """Divergence-free velocity v = curl(psi) of a vector potential psi = (psi1, psi2, psi3).

    kind='sines'  : psi = sum of random plane waves -> curl is ANALYTIC (exact, fast, div = 0 exactly).
    kind='perlin' : psi = 3 decorrelated fBm Perlin fields -> curl by central differences
                    (the classic Bridson 2007 curl-noise; ~10x slower, more organic detail).
    """

    def __init__(self, kind="sines", scale=1.0, octaves=3, seed=0, waves=12, evolve=0.15):
        self.kind, self.scale, self.octaves, self.evolve = kind, scale, octaves, evolve
        rng = np.random.default_rng(seed)
        if kind == "sines":
            k = []
            for o in range(octaves):
                d = rng.normal(size=(3, waves, 3))
                d /= np.linalg.norm(d, axis=-1, keepdims=True)
                f = scale * (2.0 ** o) * rng.uniform(0.7, 1.4, size=(3, waves, 1))
                k.append(d * f)
            self.k = np.concatenate(k, 1).astype(np.float32)               # (3, K, 3) wave vectors
            freq = np.linalg.norm(self.k, axis=-1)
            self.amp = (freq ** -1.0 / np.sqrt(self.k.shape[1])).astype(np.float32)  # (3, K)
            self.phase = rng.uniform(0, 6.283, size=(3, self.k.shape[1])).astype(np.float32)
            self.speed = rng.uniform(-1, 1, size=(3, self.k.shape[1])).astype(np.float32)
        else:
            self.noise = [Perlin3(seed + i * 101) for i in range(3)]
            self.offsets = rng.uniform(-100, 100, size=(3, 3)).astype(np.float32)

    def _psi_perlin(self, i, p, t):
        n = self.noise[i]
        o = self.offsets[i]
        out = np.zeros(len(p), np.float32)
        amp, f = 1.0, self.scale
        for _ in range(self.octaves):
            out += amp * n(p[:, 0] * f + o[0], p[:, 1] * f + o[1], p[:, 2] * f + o[2] + t * self.evolve)
            amp *= 0.5
            f *= 2.0
        return out

    def velocity(self, p: np.ndarray, t: float = 0.0) -> np.ndarray:
        if self.kind == "sines":
            # grad psi_i = sum_k amp*k*cos(k.p + phase + speed*t*evolve)
            ph = self.phase + self.speed * t * self.evolve * 6.283
            p32 = p.astype(np.float32, copy=False)
            g = np.empty((3, len(p), 3), np.float32)
            for c in range(3):                                              # BLAS matmuls, ~20x faster than einsum
                w = np.cos(p32 @ self.k[c].T + ph[c]) * self.amp[c]         # (N, K)
                g[c] = w @ self.k[c]                                        # grad psi_c, (N, 3)
        else:
            e = 1e-3 / self.scale
            g = np.zeros((3, len(p), 3), np.float32)
            for c in range(3):
                for d in range(3):
                    dp = np.zeros(3, np.float32)
                    dp[d] = e
                    g[c, :, d] = (self._psi_perlin(c, p + dp, t) - self._psi_perlin(c, p - dp, t)) / (2 * e)
        # curl: (d psi3/dy - d psi2/dz, d psi1/dz - d psi3/dx, d psi2/dx - d psi1/dy)
        return np.stack([g[2, :, 1] - g[1, :, 2],
                         g[0, :, 2] - g[2, :, 0],
                         g[1, :, 0] - g[0, :, 1]], 1)

    def divergence(self, p: np.ndarray, t: float = 0.0, e: float = 1e-3) -> np.ndarray:
        """Numerical div(v) — should be ~0 everywhere (sanity check, slide 'CN-04')."""
        div = np.zeros(len(p), np.float32)
        for d in range(3):
            dp = np.zeros(3, np.float32)
            dp[d] = e
            div += (self.velocity(p + dp, t)[:, d] - self.velocity(p - dp, t)[:, d]) / (2 * e)
        return div


def gradient_field_velocity(field: "CurlField", p, t=0.0, e=1e-3):
    """The 'wrong' field for comparison: v = grad(psi1). Has sinks/sources (div != 0) -> clumps & voids."""
    if field.kind == "sines":
        arg = p @ field.k[0].T + field.phase[0] + field.speed[0] * t * field.evolve * 6.283
        return (np.cos(arg) * field.amp[0]) @ field.k[0]
    g = np.zeros((len(p), 3), np.float32)
    for d in range(3):
        dp = np.zeros(3, np.float32)
        dp[d] = e
        g[:, d] = (field._psi_perlin(0, p + dp, t) - field._psi_perlin(0, p - dp, t)) / (2 * e)
    return g


# ---------------------------------------------------------------- point cloud files
def read_ply(path):
    """Read x,y,z (+ red,green,blue | r,g,b) from ascii or binary_little_endian PLY -> (xyz float32, rgb float32 0..1)."""
    with open(path, "rb") as fh:
        header, props, n, fmt = [], [], 0, "ascii"
        in_vertex = False
        while True:
            line = fh.readline().decode("ascii", "replace").strip()
            header.append(line)
            if line.startswith("format"):
                fmt = line.split()[1]
            elif line.startswith("element"):
                in_vertex = line.split()[1] == "vertex"
                if in_vertex:
                    n = int(line.split()[2])
            elif line.startswith("property") and in_vertex:
                parts = line.split()
                if parts[1] == "list":
                    raise SystemExit("PLY vertex list properties not supported")
                props.append((parts[2], parts[1]))
            elif line == "end_header":
                break
        tmap = {"float": "f4", "float32": "f4", "double": "f8", "float64": "f8", "uchar": "u1", "uint8": "u1",
                "char": "i1", "int8": "i1", "short": "i2", "int16": "i2", "ushort": "u2", "uint16": "u2",
                "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4"}
        if fmt == "ascii":
            data = np.loadtxt(fh, max_rows=n, ndmin=2)
            rec = {name: data[:, i] for i, (name, _) in enumerate(props)}
        else:
            end = "<" if fmt == "binary_little_endian" else ">"
            dt = np.dtype([(name, end + tmap[t]) for name, t in props])
            arr = np.frombuffer(fh.read(n * dt.itemsize), dt, count=n)
            rec = {name: arr[name] for name, _ in props}
    xyz = np.stack([rec["x"], rec["y"], rec["z"]], 1).astype(np.float32)
    keys = [k for k in (("red", "green", "blue"), ("r", "g", "b")) if all(c in rec for c in k)]
    if keys:
        rgb = np.stack([rec[c] for c in keys[0]], 1).astype(np.float32)
        if rgb.max() > 1.0:
            rgb /= 255.0
    else:
        rgb = np.ones_like(xyz)
    return xyz, rgb


def soft_bloom(img: np.ndarray, radii=(2, 6, 18), weights=(0.6, 0.35, 0.25), core=0.55) -> np.ndarray:
    """Soft, airy particle look: keep a little of the sharp core, add a stack of wider blurs.

    ~ chain of Blur TOPs added together (or Bloom TOP). Radii are in output pixels.
    """
    out = img * core
    for r, w in zip(radii, weights):
        if r > 0 and w > 0:
            out = out + box_blur(box_blur(img, r), max(1, r // 2)) * w   # 2 passes ~ gaussian
    return out


def tonemap(img: np.ndarray, exposure=1.0) -> np.ndarray:
    """Filmic-ish 1 - exp(-x): highlights roll off softly instead of clipping hard."""
    return 1.0 - np.exp(-np.clip(img, 0, None) * exposure)


# ---------------------------------------------------------------- 3D depth cues for additive particles
def mean_hits(xy, width, height):
    ix = np.clip(np.floor(xy[:, 0]).astype(np.int64), 0, width - 1)
    iy = np.clip(np.floor(xy[:, 1]).astype(np.int64), 0, height - 1)
    cnt = np.bincount(iy * width + ix, minlength=width * height)
    return float(cnt[cnt > 0].mean()) if (cnt > 0).any() else 1.0


def render_particles_3d(P, col, cam, width, height, ssaa=2, *, focus=None, dof=6.0, layers=6,
                        fog=0.6, size_by_depth=True, gain=1.0, hits=None):
    """Additive particles with real depth cues, the things that make a point cloud read as 3D:

    - perspective size: near sprites bigger (and dimmer per pixel so energy is conserved)
    - fog / atmospheric falloff: far particles darker (exp(-fog * (depth - near)))
    - depth of field: particles are split into depth slices, each slice blurred by its
      circle of confusion |depth - focus| (near and far go soft, the focus plane stays crisp)
    Returns the image at output resolution (already downsampled by ssaa).
    ~ Render TOP + Depth TOP -> Luma Blur TOP / Bokeh, with Fog in the Render.
    """
    S = max(1, ssaa)
    W, H = width * S, height * S
    xy, depth = cam.project(P)
    vis = (depth > 0.05) & (xy[:, 0] >= -8) & (xy[:, 0] < W + 8) & (xy[:, 1] >= -8) & (xy[:, 1] < H + 8)
    xy, depth, col = xy[vis], depth[vis], col[vis]
    if len(depth) == 0:
        return np.zeros((height, width, 3), np.float32)
    if focus is None:
        focus = float(np.median(depth))
    dnear = float(np.percentile(depth, 2))
    att = np.exp(-fog * np.clip(depth - dnear, 0, None) / max(focus, 1e-3) * 2.0)
    c = col[:, :3] * att[:, None]
    if size_by_depth:
        psz = np.clip(np.round(focus / depth * S * 1.0), 1, 3 * S).astype(np.int64)
        c = c / (psz[:, None].astype(np.float32) / S) ** 2
    else:
        psz = np.full(len(depth), S, np.int64)
    rgba = np.concatenate([c, np.ones((len(c), 1), np.float32)], 1)
    norm = gain / (hits if hits is not None else mean_hits(xy, W, H))
    out = np.zeros((height, width, 3), np.float32)
    if dof <= 0 or layers <= 1:
        img = splat_points(xy, depth, rgba, W, H, mode="additive", point_size=psz, gain=norm, normalize=False)
        return downsample(img, S)
    edges = np.quantile(depth, np.linspace(0, 1, layers + 1))
    for k in range(layers):
        m = (depth >= edges[k]) & ((depth < edges[k + 1]) if k < layers - 1 else (depth <= edges[k + 1]))
        if not m.any():
            continue
        img = splat_points(xy[m], depth[m], rgba[m], W, H, mode="additive", point_size=psz[m],
                           gain=norm, normalize=False)
        img = downsample(img, S)
        dmid = float(np.median(depth[m]))
        r = int(round(dof * min(1.0, abs(dmid - focus) / max(focus, 1e-3) * 2.5)))
        if r >= 1:
            img = box_blur(box_blur(img, r), max(1, r // 2))
        out += img
    return out


def fine_noise(P, t, freq=4.0, speed=1.0, seed=11, octaves=3, lacunarity=2.03, gain=0.55):
    """Animated 3D displacement noise (~ Noise POP 'Simplex 4D', time = 4th dim, with Harmonics), unit RMS per axis.

    Sum of `octaves` harmonics (fBm): each octave has `lacunarity`x the frequency, `gain`x the amplitude and
    moves faster, so large flowing shapes carry small shivering detail on top (TD Noise: Harmonics /
    Harmonic Spread / Harmonic Gain). octaves=1 is the old single-scale behaviour."""
    rng = np.random.default_rng(seed)
    out = np.zeros_like(P)
    norm = 0.0
    for o in range(max(1, octaves)):
        amp = gain ** o
        f = freq * lacunarity ** o
        for c in range(3):
            k = rng.normal(size=(6, 3)).astype(np.float32)
            k = k / np.linalg.norm(k, axis=1, keepdims=True) * f * rng.uniform(0.7, 1.5, (6, 1)).astype(np.float32)
            w = rng.uniform(0.6, 1.6, 6).astype(np.float32) * speed * 6.283 * 0.25 * (1.0 + 0.6 * o)
            ph = rng.uniform(0, 6.283, 6).astype(np.float32)
            out[:, c] += amp * (np.sin(P @ k.T + ph + w * t)).sum(1) / np.sqrt(3.0)
        norm += amp * amp
    return out / np.sqrt(norm)


def fbm(perlin, x, y, z, octaves=5, lacunarity=2.0, gain=0.5):
    """fBm of a Perlin3 (~ Noise TOP with Harmonics). Roughly unit range per octave sum."""
    out = np.zeros_like(x, dtype=np.float32)
    amp, f, tot = 1.0, 1.0, 0.0
    for o in range(octaves):
        out += amp * perlin(x * f + o * 17.3, y * f - o * 9.1, z * f + o * 3.7)
        tot += amp
        amp *= gain
        f *= lacunarity
    return out / tot * 1.6


# ---------------------------------------------------------------- opaque spheres + bokeh depth of field
def hex_kernel(radius: float, rim=0.35, angle_deg=0.0) -> np.ndarray:
    """Hexagonal aperture (6-blade iris) as a normalised blur kernel. ~ Bokeh TOP / Redshift bokeh 'blades=6'.

    rim > 0 brightens the edge (real lens bokeh discs have a brighter outline)."""
    r = max(float(radius), 0.5)
    n = int(np.ceil(r)) + 1
    y, x = np.mgrid[-n:n + 1, -n:n + 1].astype(np.float32)
    a = np.radians(angle_deg)
    x, y = x * np.cos(a) - y * np.sin(a), x * np.sin(a) + y * np.cos(a)
    s3 = np.sqrt(3.0)
    d = np.maximum(np.abs(y) / (s3 / 2), (s3 * np.abs(x) + np.abs(y)) / s3) / r      # 1 at the hexagon edge
    k = np.clip((1.0 - d) * r + 0.5, 0, 1)                                            # 1 px antialiased edge
    k *= 1.0 + rim * np.clip(d, 0, 1) ** 4
    return (k / k.sum()).astype(np.float32)


def fft_convolve(img: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """2D convolution of an (H,W,C) image with a small kernel via FFT (numpy only, zero padding)."""
    H, W = img.shape[:2]
    kh, kw = kernel.shape
    fh, fw = H + kh, W + kw
    K = np.fft.rfft2(kernel, (fh, fw))
    out = np.empty_like(img)
    for c in range(img.shape[2]):
        r = np.fft.irfft2(np.fft.rfft2(img[..., c], (fh, fw)) * K, (fh, fw))
        out[..., c] = r[kh // 2: kh // 2 + H, kw // 2: kw // 2 + W]
    return out


def splat_spheres(xy, depth, radius_px, rgb, width, height, *, light=(-0.45, 0.6, 0.65),
                  spec_power=90.0, spec=3.0, ambient=0.12, rim=0.25, max_radius=16):
    """Opaque shaded spheres (~ Geometry COMP instancing a Sphere SOP + PBR, or Houdini point render).

    Each point is drawn as a disc whose pixels get a sphere normal -> Lambert + Blinn-Phong highlight.
    Highlights are HDR (spec > 1) so that, once defocused, they bloom into bright bokeh discs.
    Returns colour (H,W,3), alpha coverage (H,W,1) and zbuf (H,W)."""
    L = np.asarray(light, np.float32)
    L = L / np.linalg.norm(L)
    Hh = L + np.array([0, 0, 1], np.float32)
    Hh = Hh / np.linalg.norm(Hh)
    col = np.zeros((height * width, 3), np.float32)
    zbuf = np.full(height * width, np.inf, np.float32)
    if len(depth) == 0:
        return col.reshape(height, width, 3), np.zeros((height, width, 1), np.float32), zbuf.reshape(height, width)
    rad = np.clip(np.asarray(radius_px, np.float32), 0.5, max_radius)
    order = np.argsort(depth, kind="stable")                              # nearest first
    cx, cy, cz, cr, cc = xy[order, 0], xy[order, 1], depth[order], rad[order], rgb[order]
    wr = cr * cz                                                          # sphere radius in depth units (px*depth)
    ix0 = np.floor(cx).astype(np.int64)
    iy0 = np.floor(cy).astype(np.int64)
    R = int(np.ceil(rad.max()))
    by_ring = {}
    for dy in range(-R, R + 1):
        for dx in range(-R, R + 1):
            d2 = dx * dx + dy * dy
            m = int(np.ceil(np.sqrt(d2)))
            if m not in by_ring:
                by_ring[m] = np.flatnonzero(cr + 0.5 > m)                 # points big enough to reach this ring
            sub = by_ring[m]
            if len(sub) == 0:
                continue
            fx = (ix0[sub] + dx + 0.5 - cx[sub]) / cr[sub]                # pixel offset from centre in radii
            fy = (iy0[sub] + dy + 0.5 - cy[sub]) / cr[sub]
            q = fx * fx + fy * fy
            ok = q <= 1.0
            ix, iy = ix0[sub] + dx, iy0[sub] + dy
            ok &= (ix >= 0) & (ix < width) & (iy >= 0) & (iy < height)
            if not ok.any():
                continue
            s = sub[ok]
            nx, ny = fx[ok], -fy[ok]
            nz = np.sqrt(np.clip(1.0 - q[ok], 0, 1))
            z = cz[s] - nz * wr[s] / max(width, height)                    # front surface of the sphere
            lin = iy[ok] * width + ix[ok]
            o = np.lexsort((z, lin))                                       # per pixel: nearest first
            lin, z, s, nx, ny, nz = lin[o], z[o], s[o], nx[o], ny[o], nz[o]
            first = np.ones(len(lin), bool)
            first[1:] = lin[1:] != lin[:-1]
            lin, z, s, nx, ny, nz = lin[first], z[first], s[first], nx[first], ny[first], nz[first]
            closer = z < zbuf[lin]
            lin, z, s, nx, ny, nz = lin[closer], z[closer], s[closer], nx[closer], ny[closer], nz[closer]
            ndl = np.clip(nx * L[0] + ny * L[1] + nz * L[2], 0, 1)
            ndh = np.clip(nx * Hh[0] + ny * Hh[1] + nz * Hh[2], 0, 1)
            fres = (1.0 - nz) ** 3 * rim
            # rim light tinted by the sphere colour (white rim turns saturated reds pink)
            shade = (cc[s] * (ambient + (1 - ambient) * ndl + 2.0 * fres)[:, None]
                     + (spec * ndh ** spec_power + 0.15 * fres)[:, None])
            col[lin] = shade
            zbuf[lin] = z
    alpha = np.isfinite(zbuf).astype(np.float32)
    return col.reshape(height, width, 3), alpha.reshape(height, width, 1), zbuf.reshape(height, width)


def render_spheres_bokeh(xy, depth, radius_px, rgb, width, height, ssaa=1, *, focus, aperture=40.0,
                         max_coc=40.0, layers=10, blades_angle=0.0, bokeh_rim=0.35, **shade):
    """Opaque spheres with lens depth of field: hexagonal bokeh, near AND far blur.

    Layered DOF (~ Render TOP + Depth TOP -> Bokeh / Luma Blur, or Redshift DOF): points are binned by
    signed circle of confusion, each bin is rendered as opaque spheres, its colour and coverage are blurred
    with a hexagon of that radius, then bins are composited back to front ('over').
    coc_px = aperture * |depth - focus| / depth (thin lens), at output resolution.
    xy / radius_px are in the ssaa-scaled pixel grid; the result is at output resolution."""
    S = max(1, ssaa)
    coc = aperture * (depth - focus) / np.maximum(depth, 1e-3)
    coc = np.clip(coc, -max_coc, max_coc)
    out = np.zeros((height, width, 3), np.float32)
    if len(depth) == 0:
        return out
    # bins: equal steps in sqrt(|coc|) so the sharp zone gets the most bins
    sgn = np.sign(coc) * np.sqrt(np.abs(coc))
    edges = np.linspace(sgn.min() - 1e-6, sgn.max() + 1e-6, layers + 1)
    idx = np.clip(np.searchsorted(edges, sgn, side="right") - 1, 0, layers - 1)
    bins = [k for k in range(layers) if (idx == k).any()]
    bins.sort(key=lambda k: -np.median(depth[idx == k]))                  # far first
    for k in bins:
        m = idx == k
        c, a, _ = splat_spheres(xy[m], depth[m], radius_px[m], rgb[m], width * S, height * S, **shade)
        ca = downsample(np.concatenate([c * a, a], 2), S)
        r = float(np.median(np.abs(coc[m])))
        if r >= 0.75:
            ca = fft_convolve(ca, hex_kernel(r, bokeh_rim, blades_angle))
        out = out * (1 - np.clip(ca[..., 3:4], 0, 1)) + ca[..., :3]
    return out


# ---------------------------------------------------------------- 2D grid fluid (FLIP-lite) for tracer particles
class Fluid2D:
    """Incompressible 2D fluid on an N x N grid over the unit square (~ Houdini FLIP solver, collapsed to 2D).

    Stable-fluids step: semi-Lagrangian advection -> collider velocity -> vorticity confinement ->
    exact pressure projection (FFT). Particles are advected through the grid velocity and carry their
    group attribute exactly, so two-colour marbling stays razor sharp although the grid is coarse.
    Colliders: list of (cx, cy, r, vx, vy) solid discs imposing their velocity (~ static/moving sphere RBDs)."""

    def __init__(self, n=128, vorticity=2.0):
        self.n = n
        self.u = np.zeros((n, n), np.float32)            # [y, x]
        self.v = np.zeros((n, n), np.float32)
        self.vort = vorticity
        c = (np.arange(n, dtype=np.float32) + 0.5) / n
        self.X, self.Y = np.meshgrid(c, c)

    def sample(self, f, x, y):
        n = self.n
        gx = np.clip(x * n - 0.5, 0, n - 1.001)
        gy = np.clip(y * n - 0.5, 0, n - 1.001)
        i, j = gx.astype(np.int64), gy.astype(np.int64)
        fx, fy = gx - i, gy - j
        return ((f[j, i] * (1 - fx) + f[j, i + 1] * fx) * (1 - fy)
                + (f[j + 1, i] * (1 - fx) + f[j + 1, i + 1] * fx) * fy)

    def velocity(self, P):
        return np.stack([self.sample(self.u, P[:, 0], P[:, 1]), self.sample(self.v, P[:, 0], P[:, 1])], 1)

    def step(self, dt, colliders=(), force=None, damping=0.0):
        """force: optional (fu, fv) arrays on the grid (~ wind map / Source Volume velocity), domain units/s^2."""
        n, u, v = self.n, self.u, self.v
        bx, by = self.X - dt * u, self.Y - dt * v                          # advect (backtrace)
        u, v = self.sample(u, bx, by), self.sample(v, bx, by)
        if force is not None:
            u, v = u + dt * force[0], v + dt * force[1]
        if damping > 0:
            u, v = u * (1 - damping * dt), v * (1 - damping * dt)
        for cx, cy, r, vx, vy in colliders:                                 # moving solid spheres
            w = np.clip((r - np.hypot(self.X - cx, self.Y - cy)) * n * 0.5 + 0.5, 0, 1)
            u, v = u * (1 - w) + vx * w, v * (1 - w) + vy * w
        if self.vort > 0:                                                    # vorticity confinement
            w = (np.gradient(v, axis=1) - np.gradient(u, axis=0)) * n
            aw = np.abs(w)
            gx, gy = np.gradient(aw, axis=1), np.gradient(aw, axis=0)
            l = np.sqrt(gx * gx + gy * gy) + 1e-6
            u = u + dt * self.vort * (gy / l) * w / n
            v = v - dt * self.vort * (gx / l) * w / n
        u, v = self.project(u, v)
        self.u, self.v = u.astype(np.float32), v.astype(np.float32)

    @staticmethod
    def project(u, v):
        """Exact pressure projection (Helmholtz) in a closed box: mirror-extend so that the normal velocity
        is odd across each wall (zero flux), FFT, remove the gradient part k(k.u)/|k|^2, crop back."""
        n_y, n_x = u.shape
        U = np.concatenate([u, -u[:, ::-1]], 1)
        U = np.concatenate([U, U[::-1]], 0)
        V = np.concatenate([v, -v[::-1]], 0)
        V = np.concatenate([V, V[:, ::-1]], 1)
        Fu, Fv = np.fft.fft2(U), np.fft.fft2(V)
        kx = np.fft.fftfreq(2 * n_x)[None, :]
        ky = np.fft.fftfreq(2 * n_y)[:, None]
        k2 = kx * kx + ky * ky
        k2[0, 0] = 1.0
        d = (kx * Fu + ky * Fv) / k2
        u = np.real(np.fft.ifft2(Fu - kx * d))[:n_y, :n_x]
        v = np.real(np.fft.ifft2(Fv - ky * d))[:n_y, :n_x]
        return u, v

    def divergence(self):
        return float(np.abs(np.gradient(self.u, axis=1) + np.gradient(self.v, axis=0)).mean() * self.n)

    def advect_particles(self, P, dt, colliders=()):
        mid = np.clip(P + 0.5 * dt * self.velocity(P), 0, 1)                # RK2
        P = np.clip(P + dt * self.velocity(mid), 1e-4, 1 - 1e-4)
        # no push-out: inside a collider the grid velocity IS the collider velocity, so particles ride along.
        # Pushing them to the surface compresses them and leaves empty voids in the wake.
        return np.clip(P, 1e-4, 1 - 1e-4).astype(np.float32)


# ---------------------------------------------------------------- audio reactivity
def read_audio(path, sr=22050) -> np.ndarray:
    """Mono float32 samples via ffmpeg (~ Audio File In CHOP). Works on audio files and on videos with sound."""
    require_ffmpeg()
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def audio_bands(samples, sr, fps, n_frames, bands=None, attack=0.6, release=0.12):
    """Per-video-frame band envelopes in 0..1 (~ Audio Analysis CHOP 'kick' / 'snare' -> Lag CHOP -> Math CHOP).

    For each frame: FFT of a 2048-sample window -> energy in each band -> onset (positive spectral flux)
    -> normalised by its 98th percentile -> lag (fast attack, slow release). bands = {name: (lo_hz, hi_hz)}."""
    bands = bands or {"kick": (35, 120), "snare": (1500, 5000), "level": (20, 10000)}
    win = 2048
    hann = np.hanning(win).astype(np.float32)
    freqs = np.fft.rfftfreq(win, 1 / sr)
    pad = np.concatenate([np.zeros(win, np.float32), samples, np.zeros(win, np.float32)])
    energy = {k: np.zeros(n_frames, np.float32) for k in bands}
    for i in range(n_frames):
        c = win + int(i / fps * sr)
        spec = np.abs(np.fft.rfft(pad[c - win // 2: c + win // 2] * hann))
        for k, (lo, hi) in bands.items():
            energy[k][i] = spec[(freqs >= lo) & (freqs < hi)].mean()
    out = {}
    for k, e in energy.items():
        x = np.log1p(e * 50)
        sig = x if k == "level" else np.maximum(np.diff(x, prepend=x[:1]), 0)   # onsets for hits, level as is
        sig = sig / (np.percentile(sig, 98) + 1e-6)
        env = np.zeros_like(sig)
        for i in range(len(sig)):                                       # Lag CHOP
            prev = env[i - 1] if i else 0.0
            a = attack if sig[i] > prev else release
            env[i] = prev + (min(sig[i], 1.5) - prev) * a
        out[k] = np.clip(env, 0, 1.5)
    return out


def synthetic_beat(n_frames, fps, bpm=120.0):
    """Kick on every beat, snare on 2 and 4, as lagged envelopes - used when no audio is given."""
    t = np.arange(n_frames) / fps
    beat = t * bpm / 60.0
    kick = np.exp(-np.mod(beat, 1.0) * 6.0)
    sn = np.exp(-np.mod(beat - 1.0, 2.0) * 7.0)
    return {"kick": kick.astype(np.float32), "snare": sn.astype(np.float32),
            "level": (0.5 + 0.5 * kick).astype(np.float32)}


# ---------------------------------------------------------------- image / video as a colour source for any method
class FrameSource:
    """Image or video as a texture that every method can look colours up in (~ Movie File In TOP feeding a
    Lookup Texture). Video frames are decoded once at `width` px wide (uint8 in memory) and loop.
    frame(i) -> (H, W, 3) float32 for output frame i at the output fps."""

    def __init__(self, path, width=480, fps=30.0):
        p = Path(path)
        if p.suffix.lower() in VIDEO_EXT:
            info = probe_video(p)
            sw, sh = info["width"], info["height"]
            if abs(_rotation(p)) % 180 == 90:          # ffmpeg auto-rotates phone video: swap the stored size
                sw, sh = sh, sw
            h = int(round(width * sh / sw / 2)) * 2
            # convert while decoding: holding all float RGBA frames first needs ~16x the memory
            self.frames = [(f[..., :3] * 255 + 0.5).astype(np.uint8) for f in VideoReader(p, width, h, fps)]
        else:
            img = Image.open(p).convert("RGB")
            h = int(round(width * img.height / img.width))
            self.frames = [np.asarray(img.resize((width, h), Image.BILINEAR), np.uint8)]
        self.n = len(self.frames)
        self.h, self.w = self.frames[0].shape[:2]
        self.aspect = self.w / self.h

    def frame(self, i=0) -> np.ndarray:
        return self.frames[i % self.n].astype(np.float32) / 255.0

    def sample(self, u, v, i=0, extend="mirror"):
        """u, v in 0..1 with v = 0 at the TOP of the image (array convention, unlike sample_texture)."""
        f = self.frame(i)
        x = _extend_f(u * (self.w - 1), self.w, extend)
        y = _extend_f(v * (self.h - 1), self.h, extend)
        x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
        x1, y1 = np.minimum(x0 + 1, self.w - 1), np.minimum(y0 + 1, self.h - 1)
        fx, fy = (x - x0)[..., None], (y - y0)[..., None]
        return ((f[y0, x0] * (1 - fx) + f[y0, x1] * fx) * (1 - fy) + (f[y1, x0] * (1 - fx) + f[y1, x1] * fx) * fy)


def _extend_f(x, n, mode):
    if mode == "repeat":
        return np.mod(x, n - 1)
    if mode == "mirror":
        x = np.mod(x, 2 * (n - 1))
        return np.where(x > n - 1, 2 * (n - 1) - x, x)
    return np.clip(x, 0, n - 1)


def _rotation(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream_side_data=rotation", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout.strip()
    try:
        return int(float(out.splitlines()[0])) if out else 0
    except ValueError:
        return 0


def cover_uv(x, y, frame_aspect, src_aspect):
    """Frame coords x, y in 0..1 -> source uv so the source COVERS the frame (centre crop, no stretch)."""
    if src_aspect > frame_aspect:
        return (x - 0.5) * frame_aspect / src_aspect + 0.5, y
    return x, (y - 0.5) * src_aspect / frame_aspect + 0.5


# ---------------------------------------------------------------- monocular depth (photo / video -> depth)
DEPTH_MODEL_URL = ("https://github.com/fabio-sim/Depth-Anything-ONNX/releases/download/v1.0.0/"
                   "depth_anything_vits14.onnx")
DEPTH_MODEL_CACHE = Path.home() / ".cache" / "visual-synthesis" / "depth_anything_vits14.onnx"


def fetch_depth_model(path=None) -> Path:
    """Download Depth Anything (ViT-S, ONNX, ~100 MB) once into the cache. Needs github.com reachable."""
    import urllib.request
    p = Path(path) if path else DEPTH_MODEL_CACHE
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".part")
        print(f"downloading depth model -> {p}", flush=True)
        urllib.request.urlretrieve(DEPTH_MODEL_URL, tmp)
        tmp.rename(p)
    return p


class DepthAnything:
    """Relative depth from one RGB image (~ the 'Depth Anything' step of photo -> 3D tutorials; in TD a
    depth camera / NVIDIA depth TOP, in Blender the TrueDepth add-on). Needs `pip install onnxruntime`.

    __call__(rgb float HxWx3 0..1) -> disparity (HxW, float32, larger = nearer), NOT normalised:
    the model is affine-invariant, so normalise per shot with `normalize_disparity`."""

    def __init__(self, model_path=None, long_side=518):
        import onnxruntime as ort
        p = Path(model_path) if model_path else DEPTH_MODEL_CACHE
        if not p.exists():
            p = fetch_depth_model(p)
        self.sess = ort.InferenceSession(str(p), providers=["CPUExecutionProvider"])
        self.name = self.sess.get_inputs()[0].name
        self.long_side = long_side

    def __call__(self, rgb):
        h, w = rgb.shape[:2]
        s = self.long_side / max(h, w)
        th, tw = max(14, int(round(h * s / 14)) * 14), max(14, int(round(w * s / 14)) * 14)
        im = Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8)).resize((tw, th), Image.BICUBIC)
        x = (np.asarray(im, np.float32) / 255 - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
        y = self.sess.run(None, {self.name: x.transpose(2, 0, 1)[None].astype(np.float32)})[0][0, 0]
        return np.asarray(Image.fromarray(y.astype(np.float32)).resize((w, h), Image.BICUBIC), np.float32)


def normalize_disparity(d, lo_pct=1.0, hi_pct=99.5):
    lo, hi = np.percentile(d, [lo_pct, hi_pct])
    return np.clip((d - lo) / max(hi - lo, 1e-6), 0, 1).astype(np.float32)
