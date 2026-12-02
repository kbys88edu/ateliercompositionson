# 07 Wavy particle sheets in the wind

Particles emitted from lines drift downwind; their position is a function of **life (PartLifeNormalized 0..1)**, so travelling waves and folds grow as they age and the particle stream reads as soft silk / aurora ribbons blowing in the wind.
Script: `scripts/wavy_particles.py`

## TD network (tutorial) → flags
| Step | TD (POPs) | Flag |
|---|---|---|
| 1 Emitter | Line/Plane POP → Particle POP (birth from points, Life Expect) | `--sheets 3 --particles 600000 --life 6` |
| 2 Waves by age | Math Mix POP using PartLifeNormalized: P += wave·life | `--amp 0.42 --freq 1.3 --wave-speed 0.6 --travel 3.2` |
| 3 Folds | second Math Mix term (offset z by cos of the wave) | `--fold 0.3` |
| 4 Wind | Noise POP (small) + time-varying amplitude | `--flutter 0.025 --gust 0.5` |
| 5 Colour | Ramp TOP looked up by PartLifeNormalized | `--palette ice|aurora|ember|mist` |
| 6 Render | Point sprites additive → Bloom / stacked Blur TOPs | `--streak 4 --bloom 1 --exposure 4` |

## Soft + wind texture — what does it
| Ingredient | Why it reads as soft / windy | Flag |
|---|---|---|
| Fade in/out over life (sin π·life) | no particle pops on or off | built in |
| Sub-frame motion streaks | each particle is a short smear along its motion | `--streak`, `--streak-len` |
| Gust envelope | amplitude and wave speed breathe over seconds, like real wind | `--gust` |
| Fine flutter (curl noise) | edges shiver like fabric | `--flutter` |
| Sheet thickness | ribbon edges are hazy, not razor lines | `--spread` |
| Stacked soft bloom + filmic tonemap | glow without hard white clipping | `--bloom`, `--exposure` |

The same soft/wind treatment is available for Method 02: `curl_noise_particles.py --soft 1 --wind 0.3,0.05,0 --gust 0.6`.

## Tuning
- Calm breeze: `--gust 0.2 --amp 0.3 --wave-speed 0.4`. Storm: `--gust 1 --amp 0.6 --flutter 0.05`.
- Silkier (denser) at the cost of time: `--particles 1000000`. Preview: `--particles 200000 --streak 1`.
- ~2.8 s/frame at 540×676 with defaults (600k particles × 4 streak samples).
