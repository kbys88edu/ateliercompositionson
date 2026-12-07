# 14 Prism sparkle (physically based "prisming")

Footage shot through a hand-held cut crystal held right in front of the lens. The scene dissolves into overlapping, softly cross-fading ghost images with silky light streaks, thin bright filaments, rainbow fringes and a pearly veil.

Script: `scripts/prism_sparkle.py` · Reference: a Pinterest prism-light clip.

**This method is an optics simulation, not a filter stack.** Four filter-stack versions (Voronoi displace + blur + overlays) were rejected by the user as "not reaching the texture". The look only appeared once the real optical layout was simulated. If a prism / crystal / glass look is asked for, start from the physics below.

## Optics survey — what actually happens in prism photography

| Phenomenon | Cause | Term in the renderer |
|---|---|---|
| Shifted, overlapping ghost images | Each facet is a thin prism. Snell's law at the entry and exit face deviates the view by about (n − 1)·α for wedge angle α. A 20° wedge of n = 1.78 glass shifts the view ~500 px at 1080 px width | Exact vector refraction twice per facet and pixel (`refract`), `--wedge 8,30` |
| Soft borders but sharp content | The lens is focused on the scene and the crystal is centimetres from the lens. A pixel collects light through every facet its aperture cone touches. This is the key difference from a blur filter: the facet outlines are defocused, the scene is not | Coverage of facet *f* = facet mask ∗ aperture disc (FFT at ¼ res), `--aperture 0.13`, `--facet 0.2` |
| Rainbow fringes | The refractive index depends on wavelength. Sellmeier equation: n² − 1 = Σ Bᵢλ²/(λ² − Cᵢ). Blue is deviated more than red, and the fringe width grows with the deviation | Schott coefficients for `--glass bk7 \| f2 \| sf11`. R, G, B bands at 610 / 545 / 465 nm are traced separately, with the wavelength jittered inside each band |
| Light streaks, feather-like wisps | Facets are curved (flutes) and hand-made glass is wavy, so the deviation differs across the aperture (astigmatism). Every scene point smears into a line of length ≈ aperture × curvature × (n − 1). Small HDR highlights become thin bright filaments | Smear vector v = (n − 1)·f·ρ·(κ e eᵀ + Dw)·e, sampled with `--taps 31` aperture samples (chord-weighted, dithered). `--streak`, `--flat`, `--flute swirl`, `--wavy` |
| Mirrored ghosts | Total internal reflection where the exit angle exceeds the critical angle (34° for SF11) | TIR mask → reflected ray |
| Pearly, silvery veil | Fresnel reflection at both faces (8 % each at normal incidence for n = 1.78, more at grazing angles). The lost light returns as veiling glare | Unpolarised Fresnel transmittance per pixel; `--glare` |
| Sparkle | Speculars are far brighter than white in the footage. Smeared and dispersed, they stay bright | `--hdr 10` restores highlight headroom before tracing |
| Slow water-like motion | The hand turns, drifts and tilts the crystal; the waviness phases evolve | `--spin --drift --tilt --flow-speed` |
| Shake blur | The camera moves during the exposure | `--shake`, `--shutter` (frames) |
| Vignetting, halation | cos⁴ falloff, lens bloom | built in, `--bloom` |

Glass numbers (printed at start-up):

| Glass | n_d | n_B − n_R | R–B fringe for a 24° wedge |
|---|---|---|---|
| BK7 crown | 1.517 | 0.008 | ~6 px |
| F2 flint | 1.620 | 0.018 | ~13 px |
| SF11 dense flint (default) | 1.785 | 0.032 | ~25 px |

Fringe widths are for 1080 px width and a 40° lens.

## Layout and units
- Pinhole camera with vertical `--fov 40` (a ~50 mm lens); f = (H/2)/tan(fov/2) in pixels.
- The crystal is a plate: a flat entry face, and an exit face made of Voronoi facets on a jittered grid.
- Each facet has its own wedge angle and direction, and a cylindrical flute curvature. A smooth waviness (6 plane waves) and the hand tilt are added to every facet.
- ρ = `--aperture` × W is the aperture radius projected on the crystal. It is both the blur radius of the facet borders and the lever arm of the astigmatic smear.
- The scene is at infinity. The outgoing ray direction maps straight to a pixel of the footage, mirrored outside the frame.

## Stages
- `--show source`: the HDR scene after shake blur.
- `--show coverage`: which facet feeds which pixel (soft colour patches; no hard borders should be visible).
- A still at time t: `--out x.png --at 3`.

## Tuning
- **Defaults = the user-approved look (v6, "more abstract, longer streaks"):** `--wedge 8,30 --facet 0.2 --streak 0.17 --wavy 2.4 --flat 0.05 --taps 31`. Raise `--taps` with `--streak` (about 180 × streak), or the streaks break into bands.
- **More recognisable:** `--wedge 2,10 --facet 0.4`. **The earlier v5 look:** `--wedge 5,24 --facet 0.27 --streak 0.05 --flat 0.25 --wavy 1.2 --taps 17`.
- **Crisper ghosts:** `--streak 0.02 --flat 0.6 --wavy 0.5 --taps 9`.
- **Stronger rainbow:** `--glass sf11` with larger wedges. **Subtle:** `--glass bk7`.
- **Softer cross-fades:** `--aperture 0.2`. **Visible facet shapes:** `--aperture 0.04`.
- **More sparkle:** `--hdr 20`, and footage with small bright highlights (jewellery, water, eyes, sequins).
- **Random streak directions instead of arcs:** `--flute random`.
- **Brightness:** `--exposure` (a source with few highlights renders dim and grey: raise `--exposure` and `--hdr`); `--glare 0` removes the veil for more contrast.

## Cost
~25 s/frame single-threaded at 1080×1350 with the default 31 taps (~15 s with 17). Render in parallel chunks with `--range a:b` (see SKILL.md Step 3). Preview with `--size 540x676 --taps 9`.

## Limits of the model
- The crystal is a thin plate: no ray walk between faces, and a single TIR bounce.
- The aperture is sampled along one axis (the dominant smear direction), not over the full disc.
- The scene is flat, at infinity.
- A full path tracer (Blender Cycles / Houdini Karma with spectral dispersion, or a GLSL ray marcher in TouchDesigner) removes these limits when a GPU is available. The parameters here (glass, wedge angles, aperture, distances) carry over directly.
