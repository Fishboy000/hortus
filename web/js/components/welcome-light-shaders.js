window.Garden = window.Garden || {};
(function (G) {
'use strict';

const WINDOW_SHADER = `
    uniform vec2 uHalf;
    uniform vec4 uWindow;
    uniform float uWindowAngle;
    uniform float uWindowOn;
    float windowMask(vec2 p, out float falloff) {
      falloff = 1.0;
      if (uWindowOn < 0.5) return 1.0;
      vec2 d = p - uWindow.xy;
      if (uWindowOn > 1.5) {
        vec2 e = d / vec2(uWindow.z * 1.35, uWindow.z);
        float r = length(e);
        falloff = mix(0.55, 1.0, 1.0 - smoothstep(0.0, 1.0, r));
        return 1.0 - smoothstep(0.35, 1.0, r);
      }
      float c = cos(uWindowAngle);
      float s = sin(uWindowAngle);
      vec2 r = vec2(c * d.x + s * d.y, -s * d.x + c * d.y);
      float size = uWindow.z;
      float soft = uWindow.w;
      float halfLen = size * 1.3;
      float persp = 1.0 + 0.3 * clamp(r.x / halfLen, -1.0, 1.0);
      float y = r.y / persp;
      float halfW = size * 0.5;
      float across = smoothstep(-halfW - soft, -halfW + soft, y) * (1.0 - smoothstep(halfW - soft, halfW + soft, y));
      float along = smoothstep(-halfLen - soft * 2.0, -halfLen + soft * 2.0, r.x) * (1.0 - smoothstep(halfLen - soft * 2.0, halfLen + soft * 2.0, r.x));
      float bar = size * 0.016;
      float mullion = 1.0 - (1.0 - smoothstep(bar, bar + soft * 0.8, abs(y))) * 0.94;
      float transom = 1.0 - (1.0 - smoothstep(bar, bar + soft * 0.8, abs(r.x + halfLen * 0.28))) * 0.9;
      falloff = mix(0.5, 1.0, 1.0 - smoothstep(-halfLen, halfLen, r.x)) * mix(0.8, 1.0, 1.0 - smoothstep(0.0, halfW, abs(y)));
      return across * along * mullion * transom;
    }
  `;

G.welcomeLightShaders = {
  quadVertex: `
    attribute vec2 a_position;
    varying vec2 vUv;
    void main() {
      vUv = a_position * 0.5 + 0.5;
      gl_Position = vec4(a_position, 0.0, 1.0);
    }
  `,
  leafVertex: `
    attribute vec2 a_position;
    attribute vec4 iLeaf;
    attribute vec4 iShape;
    uniform vec2 uHalf;
    varying vec2 vLocal;
    varying vec4 vShape;
    varying float vLength;
    void main() {
      float r = iLeaf.w * 0.5;
      float halfWidth = r * iShape.x;
      vec2 extent = vec2(r, halfWidth) + iShape.y * 2.4 + 0.003;
      vec2 local = a_position * extent;
      float c = cos(iLeaf.z);
      float s = sin(iLeaf.z);
      vec2 world = iLeaf.xy + vec2(c * local.x - s * local.y, s * local.x + c * local.y);
      gl_Position = vec4(world / uHalf, 0.0, 1.0);
      vLocal = local;
      vShape = iShape;
      vLength = iLeaf.w;
    }
  `,
  leafFragment: `
    precision highp float;
    varying vec2 vLocal;
    varying vec4 vShape;
    varying float vLength;
    float sdLeaf(vec2 p, float len, float ratio) {
      float r = len * 0.5;
      float w = max(r * ratio, 1e-4);
      float R = (r * r + w * w) / (2.0 * w);
      float d = R - w;
      vec2 q = abs(p);
      return max(length(vec2(q.x, q.y + d)) - R, q.x - r);
    }
    void main() {
      float sd = sdLeaf(vLocal, vLength, vShape.x);
      float occ = 1.0 - smoothstep(-vShape.y, vShape.y, sd);
      gl_FragColor = vec4(occ * vShape.z);
    }
  `,
  stemVertex: `
    attribute vec2 a_position;
    attribute vec4 iStem;
    attribute vec4 iStemShape;
    uniform vec2 uHalf;
    varying vec2 vWorld;
    varying vec4 vSegment;
    varying vec4 vShape;
    void main() {
      vec2 a = iStem.xy;
      vec2 b = iStem.zw;
      vec2 axis = b - a;
      float len = max(length(axis), 1e-5);
      vec2 dir = axis / len;
      vec2 perp = vec2(-dir.y, dir.x);
      float pad = iStemShape.x + iStemShape.y * 2.4 + 0.003;
      vec2 center = (a + b) * 0.5;
      vec2 world = center + dir * a_position.x * (len * 0.5 + pad) + perp * a_position.y * pad;
      gl_Position = vec4(world / uHalf, 0.0, 1.0);
      vWorld = world;
      vSegment = iStem;
      vShape = iStemShape;
    }
  `,
  stemFragment: `
    precision highp float;
    varying vec2 vWorld;
    varying vec4 vSegment;
    varying vec4 vShape;
    void main() {
      vec2 pa = vWorld - vSegment.xy;
      vec2 ba = vSegment.zw - vSegment.xy;
      float h = clamp(dot(pa, ba) / max(dot(ba, ba), 1e-8), 0.0, 1.0);
      float sd = length(pa - ba * h) - vShape.x;
      float occ = 1.0 - smoothstep(-vShape.y, vShape.y, sd);
      gl_FragColor = vec4(occ * vShape.z);
    }
  `,
  windowShader: WINDOW_SHADER,
  shadowFragment: `
    precision highp float;
    uniform sampler2D uMask;
    uniform vec3 uBackground;
    uniform vec3 uShadowTint;
    uniform float uSun;
    uniform float uStrength;
    uniform float uGrain;
    uniform float uTime;
    varying vec2 vUv;
    ${WINDOW_SHADER}
    float hash(vec2 p) {
      vec2 q = fract(p * vec2(0.1031, 0.1030));
      float d = dot(q, q.yx + 19.19);
      return fract((q.x + q.y) * (q.x + d));
    }
    void main() {
      vec2 p = (vUv * 2.0 - 1.0) * uHalf;
      float shade = texture2D(uMask, vUv).r;
      float falloff;
      float win = windowMask(p, falloff);
      float lit = win * (1.0 - shade);
      float amount = clamp((1.0 - lit) * uSun * uStrength, 0.0, 1.0);
      vec3 color = uBackground * (1.0 - amount * (1.0 - uShadowTint));
      /* 颗粒跟着整张纸走，不跟着阴影走。原来是 grainOn 只在 amount>0 处开放，
         等于"阴影区才有噪点"，浅色近白底上读起来是脏渍而不是纸纤维。同时去掉
         逐帧变化的 uTime——静态颗粒才像纸，每帧重算的颗粒像视频噪点。 */
      float n = hash(gl_FragCoord.xy) - 0.5;
      color += n * uGrain * 0.08;
      color += (hash(gl_FragCoord.xy * 1.7) - 0.5) / 255.0;
      gl_FragColor = vec4(clamp(color, 0.0, 1.0), 1.0);
    }
  `,
  emissionFragment: `
    precision highp float;
    uniform sampler2D uMask;
    uniform vec3 uLightColor;
    uniform vec3 uShadowColor;
    uniform float uSun;
    uniform float uIntensity;
    varying vec2 vUv;
    ${WINDOW_SHADER}
    void main() {
      vec2 p = (vUv * 2.0 - 1.0) * uHalf;
      float shade = texture2D(uMask, vUv).r;
      float falloff;
      float win = windowMask(p, falloff);
      vec3 light = uLightColor * (1.0 - shade) + uShadowColor * shade * 0.08;
      vec3 emission = light * win * falloff * uSun * uIntensity;
      gl_FragColor = vec4(emission, 1.0);
    }
  `,
  blurHorizontalFragment: `
    precision highp float;
    uniform sampler2D uSource;
    uniform vec2 uTexel;
    varying vec2 vUv;
    vec3 tap(vec2 d) { return texture2D(uSource, vUv + d * uTexel).rgb; }
    void main() {
      vec3 a = tap(vec2(-2.0, 2.0));
      vec3 b = tap(vec2(0.0, 2.0));
      vec3 c = tap(vec2(2.0, 2.0));
      vec3 d = tap(vec2(-2.0, 0.0));
      vec3 e = tap(vec2(0.0));
      vec3 f = tap(vec2(2.0, 0.0));
      vec3 g = tap(vec2(-2.0, -2.0));
      vec3 h = tap(vec2(0.0, -2.0));
      vec3 i = tap(vec2(2.0, -2.0));
      vec3 j = tap(vec2(-1.0, 1.0));
      vec3 k = tap(vec2(1.0, 1.0));
      vec3 l = tap(vec2(-1.0, -1.0));
      vec3 m = tap(vec2(1.0, -1.0));
      vec3 color = e * 0.125 + (a + c + g + i) * 0.03125 + (b + d + f + h) * 0.0625 + (j + k + l + m) * 0.125;
      gl_FragColor = vec4(color, 1.0);
    }
  `,
  blurVerticalFragment: `
    precision highp float;
    uniform sampler2D uSource;
    uniform vec2 uTexel;
    varying vec2 vUv;
    vec3 tap(vec2 d) { return texture2D(uSource, vUv + d * uTexel).rgb; }
    void main() {
      vec3 color = tap(vec2(0.0)) * 4.0
        + (tap(vec2(-1.0, 0.0)) + tap(vec2(1.0, 0.0)) + tap(vec2(0.0, -1.0)) + tap(vec2(0.0, 1.0))) * 2.0
        + tap(vec2(-1.0, -1.0)) + tap(vec2(1.0, -1.0)) + tap(vec2(-1.0, 1.0)) + tap(vec2(1.0, 1.0));
      gl_FragColor = vec4(color / 16.0, 1.0);
    }
  `,
  compositeFragment: `
    precision highp float;
    uniform sampler2D uEmission;
    uniform sampler2D uBloom;
    uniform vec3 uBackground;
    uniform vec2 uResolution;
    uniform float uBloomStrength;
    uniform float uGrain;
    uniform float uTime;
    varying vec2 vUv;
    vec3 neutral(vec3 color) {
      const float start = 0.76;
      const float desaturation = 0.15;
      float x = min(color.r, min(color.g, color.b));
      float offset = x < 0.08 ? x - 6.25 * x * x : 0.04;
      color -= offset;
      float peak = max(color.r, max(color.g, color.b));
      if (peak < start) return color;
      const float d = 1.0 - start;
      float next = 1.0 - d * d / (peak + d - start);
      color *= next / peak;
      float g = 1.0 - 1.0 / (desaturation * (peak - next) + 1.0);
      return mix(color, vec3(next), g);
    }
    float hash(vec2 p) {
      vec2 q = fract(p * vec2(0.1031, 0.1030));
      float d = dot(q, q.yx + 19.19);
      return fract((q.x + q.y) * (q.x + d));
    }
    void main() {
      vec2 c = vUv - 0.5;
      vec2 shift = c * 1.4 / uResolution.y;
      vec3 emission;
      emission.r = texture2D(uEmission, vUv + shift).r;
      emission.g = texture2D(uEmission, vUv).g;
      emission.b = texture2D(uEmission, vUv - shift).b;
      emission += texture2D(uBloom, vUv).rgb * uBloomStrength;
      vec3 light = neutral(max(emission, 0.0));
      light = pow(light, vec3(1.0 / 2.2));
      vec3 color = 1.0 - (1.0 - uBackground) * (1.0 - light);
      gl_FragColor = vec4(clamp(color, 0.0, 1.0), 1.0);
    }
  `,
};
})(window.Garden);
