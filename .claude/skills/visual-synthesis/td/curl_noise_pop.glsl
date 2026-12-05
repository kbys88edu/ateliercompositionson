// GLSL POP (or GLSL Advanced POP) compute — Method 02 Curl noise advection, analytic sine potential
// Attribute P (vec3) is read and written; run inside a Feedback POP loop so positions accumulate.
// Uniforms: uTime (absTime.seconds), uDt (1/60), uSpeed, uScale
uniform float uTime; uniform float uDt; uniform float uSpeed; uniform float uScale;

// psi_c = sum_k sin(k.p + phase) / |k|  -> grad is analytic, curl(grad-free) has div = 0 exactly
vec3 gradPsi(int c, vec3 p) {
    vec3 g = vec3(0.0);
    for (int k = 0; k < 8; k++) {
        float fk = float(k) + float(c) * 8.0;
        vec3 dir = normalize(vec3(sin(fk * 1.7), cos(fk * 2.3), sin(fk * 0.9 + 1.0)));
        vec3 kv = dir * uScale * (1.0 + float(k % 3));
        float ph = fk * 2.1 + uTime * 0.15 * (k % 2 == 0 ? 1.0 : -1.0);
        g += kv * cos(dot(kv, p) + ph) / length(kv);
    }
    return g;
}

void main() {
    const uint id = TDIndex();
    if (id >= TDNumElements()) return;
    vec3 p = TDIn_P();
    vec3 g1 = gradPsi(0, p), g2 = gradPsi(1, p), g3 = gradPsi(2, p);
    vec3 v = vec3(g3.y - g2.z, g1.z - g3.x, g2.x - g1.y);
    P[id] = p + v * uSpeed * uDt;
}
