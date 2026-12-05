# 02 Curl-noise particles

Velocity `v = curl(ψ)` of a vector potential ψ built from three noise fields. Because div(curl) = 0 the flow is incompressible: particles swirl like smoke/fluid without collapsing into points or opening holes — no fluid solver needed.
Script: `scripts/curl_noise_particles.py`

## TD network
`Grid POP` → `Lookup Texture POP` (colours, method 01) → `Feedback POP` loop:
`Noise POP` ×3 (offset seeds = ψ1, ψ2, ψ3) → curl (GLSL POP / Math with derivatives) → `P += v·dt` → back into Feedback → `Render TOP` (→ `Feedback TOP` for trails).

curl components: `(∂ψ3/∂y − ∂ψ2/∂z, ∂ψ1/∂z − ∂ψ3/∂x, ∂ψ2/∂x − ∂ψ1/∂y)`.

## Flags
| Idea | Flag |
|---|---|
| noise type: `sines` = sum of plane waves, analytic curl, exact & fast; `perlin` = Bridson-style fBm, finite differences, more organic, ~10× slower | `--noise` |
| eddy size (frequency), octaves | `--scale 1.6`, `--octaves 3` |
| particle speed (units/s; plane spans 2) | `--speed 0.22` |
| how fast the field itself changes | `--evolve` |
| integrator: RK2 midpoint, substeps | `--substeps` |
| seed shape | `--seed-shape image|sphere|cube` |
| recolour from texture at current position | `--resample` |
| streamline trails (Feedback TOP decay) | `--trails 0.85` |
| return particles home over time | `--respawn 0.2` |
| the wrong field for comparison (grad ψ → clumps/voids) | `--field gradient` |
| prove div ≈ 0 | `--check-div` (curl ≈ 1e-4…1e-3 vs gradient ≈ 3…14) |

## Tuning
- Image dissolve: start from the image (`--seed-shape image`), short `--seconds 3–6`; larger `--speed` dissolves faster.
- Smoke look: `--trails 0.9 --gain 0.8 --point-size 1`.
