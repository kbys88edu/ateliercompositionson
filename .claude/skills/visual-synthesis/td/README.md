# TouchDesigner route

Use when SKILL.md Step 1 picks TD (realtime, or heavy job on a machine that has TD).
Claude cannot click in TD; it builds by **Python in the Textport** (Alt+T) or by giving the user exact steps. Prefer the script: paste it, it creates the network inside `/project1`.

## Builder script (paste into Textport, adjust `METHOD`)
```python
# Creates the base network for a method inside /project1. Parameters follow methods/NN-*.md.
METHOD = 'datamosh'   # 'datamosh' | 'texture_points' | 'grass'
p = op('/project1')
def mk(t, name, x, y):
    o = p.create(t, name); o.nodeX, o.nodeY = x, y; return o

if METHOD == 'datamosh':
    mv = mk(moviefileinTOP, 'movie', 0, 0)
    mv.par.file = app.samplesFolder + '/Map/Count.mov'          # footage with constant motion
    fl = mk(opticalflowTOP, 'flow', 200, -150) if hasattr(td, 'opticalflowTOP') else None
    gl = mk(glslmultiTOP, 'mosh', 400, 0)
    fb = mk(feedbackTOP, 'fb', 200, -300)
    fb.par.top = gl.name
    gl.inputConnectors[0].connect(mv)
    if fl: fl.inputConnectors[0].connect(mv); gl.inputConnectors[1].connect(fl)
    gl.inputConnectors[2 if fl else 1].connect(fb)
    fb.inputConnectors[0].connect(mv)
    gl.par.pixeldat = mk(textDAT, 'mosh_pixel', 400, -200).name
    print('Paste td/datamosh_pixel.glsl into mosh_pixel; if no opticalflowTOP exists, drag Palette > Tools > opticalFlow in and wire it to input 1.')

elif METHOD == 'texture_points':
    mv = mk(moviefileinTOP, 'tex', 0, 0)
    g = mk(gridPOP, 'grid', 0, -150)
    lk = mk(lookuptexturePOP, 'lookup', 200, -150)
    lk.inputConnectors[0].connect(g); lk.inputConnectors[1].connect(mv)
    print('Set lookup: Index Attribute Tex, U Tex(0) V Tex(1), Unit Normalized. Then Geometry COMP + Camera + Render TOP.')

elif METHOD == 'grass':
    ln = mk(lineSOP, 'blade', 0, 0); ln.par.points = 24
    gr = mk(gridSOP, 'field', 0, -150); gr.par.rows = gr.par.cols = 150
    cp = mk(copySOP, 'copy', 200, -75)
    cp.inputConnectors[0].connect(ln); cp.inputConnectors[1].connect(gr)
    nz = mk(noiseSOP, 'wind', 400, -75); nz.inputConnectors[0].connect(cp)
    print('Continue with methods/03-living-grass.md table (Pattern, Group P(2)>0.168, curl3d, Math 1,1,2, LineSmooth 32, Ramp lookup).')
```
Operator class names differ between TD builds (POPs need 2025+). If `create` fails with an unknown type, tell the user the node name from the method table and let them place it; keep the parameter values.

## Shaders
- `datamosh_pixel.glsl` — GLSL Multi TOP pixel shader for Method 05 (inputs: movie, opticalFlow, Feedback).
- `curl_noise_pop.glsl` — GLSL POP compute for Method 02 inside a Feedback POP.

## Rendering out
`Movie File Out TOP` → H.264, or record realtime. For Instagram use 1080×1350 or 1080×1920, 30 fps.
To finish/encode outside TD, the code route's ffmpeg settings (`-c:v libx264 -pix_fmt yuv420p -crf 18 -movflags +faststart`) are safe.
