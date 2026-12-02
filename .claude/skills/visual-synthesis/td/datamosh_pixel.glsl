// GLSL Multi TOP pixel shader — Method 05 Datamosh
// inputs: 0 = Movie File In (current frame)
//         1 = opticalFlow output (R,G = motion in UV units; scale with uGain)
//         2 = Feedback TOP whose Target TOP is this GLSL Multi (previous output)
// Uniforms page (Vectors): uGain, uBlock (px), uRefresh (0..1), uAmount (0..1), uFrame (absTime.frame)
// I-frame: pulse the Feedback TOP's Reset (e.g. from a CHOP/keyboard) to restart the smear.
uniform float uGain;
uniform float uBlock;
uniform float uRefresh;
uniform float uAmount;
uniform float uFrame;

out vec4 fragColor;

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }

void main()
{
    vec2 res   = uTD2DInfos[0].res.zw;                     // width, height in px
    vec2 block = floor(vUV.st * res / uBlock);              // 5: which macroblock
    vec2 buv   = (block + 0.5) * uBlock / res;              // block centre UV
    vec2 mot   = texture(sTD2DInputs[1], buv).rg * uGain;   // 1: motion, constant per block

    vec4 col    = texture(sTD2DInputs[0], vUV.st);           // clean frame
    vec4 moshed = texture(sTD2DInputs[2], vUV.st - mot);     // 2+3: drag previous output by motion

    float n = hash(block + floor(uFrame));                   // 6: per-block noise
    if (n < uRefresh) moshed = col;                          //    random clean blocks

    fragColor = TDOutputSwizzle(mix(col, moshed, uAmount));  // 4: blend
}
