window.Garden = window.Garden || {};
(function (G) {
'use strict';

const shaders = G.welcomeLightShaders;
const geometry = G.welcomeLightGeometry;

function compile(gl, type, source) {
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
  return shader;
}

function makeProgram(gl, vertexSource, fragmentSource, uniformNames) {
  const program = gl.createProgram();
  const vertex = compile(gl, gl.VERTEX_SHADER, vertexSource);
  const fragment = compile(gl, gl.FRAGMENT_SHADER, fragmentSource);
  gl.attachShader(program, vertex);
  gl.attachShader(program, fragment);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
  gl.deleteShader(vertex);
  gl.deleteShader(fragment);
  const uniforms = {};
  for (const name of uniformNames) uniforms[name] = gl.getUniformLocation(program, name);
  return {
    program, uniforms,
    position: gl.getAttribLocation(program, 'a_position'),
    leaf: gl.getAttribLocation(program, 'iLeaf'), shape: gl.getAttribLocation(program, 'iShape'),
    stem: gl.getAttribLocation(program, 'iStem'), stemShape: gl.getAttribLocation(program, 'iStemShape'),
  };
}

function makePrograms(gl) {
  const common = ['uHalf', 'uWindow', 'uWindowAngle', 'uWindowOn'];
  return {
    leaf: makeProgram(gl, shaders.leafVertex, shaders.leafFragment, ['uHalf']),
    stem: makeProgram(gl, shaders.stemVertex, shaders.stemFragment, ['uHalf']),
    shadow: makeProgram(gl, shaders.quadVertex, shaders.shadowFragment,
      [...common, 'uMask', 'uBackground', 'uShadowTint', 'uSun', 'uStrength', 'uGrain', 'uTime']),
    emission: makeProgram(gl, shaders.quadVertex, shaders.emissionFragment,
      [...common, 'uMask', 'uLightColor', 'uShadowColor', 'uSun', 'uIntensity']),
    horizontal: makeProgram(gl, shaders.quadVertex, shaders.blurHorizontalFragment, ['uSource', 'uTexel']),
    vertical: makeProgram(gl, shaders.quadVertex, shaders.blurVerticalFragment, ['uSource', 'uTexel']),
    composite: makeProgram(gl, shaders.quadVertex, shaders.compositeFragment,
      ['uEmission', 'uBloom', 'uBackground', 'uResolution', 'uBloomStrength', 'uGrain', 'uTime']),
  };
}

function floatType(gl) {
  const half = gl.getExtension('OES_texture_half_float');
  const linear = gl.getExtension('OES_texture_half_float_linear');
  if (!half || !linear) return gl.UNSIGNED_BYTE;
  const texture = gl.createTexture();
  const framebuffer = gl.createFramebuffer();
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, half.HALF_FLOAT_OES, null);
  gl.bindFramebuffer(gl.FRAMEBUFFER, framebuffer);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
  const complete = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  gl.deleteFramebuffer(framebuffer);
  gl.deleteTexture(texture);
  return complete ? half.HALF_FLOAT_OES : gl.UNSIGNED_BYTE;
}

function makeTarget(gl, type) {
  const texture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return { texture, framebuffer: gl.createFramebuffer(), width: 0, height: 0, type };
}

function resizeTarget(gl, target, width, height) {
  if (target.width === width && target.height === height) return;
  target.width = width;
  target.height = height;
  gl.bindTexture(gl.TEXTURE_2D, target.texture);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, width, height, 0, gl.RGBA, target.type, null);
  gl.bindFramebuffer(gl.FRAMEBUFFER, target.framebuffer);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, target.texture, 0);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
}

function makeBuffers(gl) {
  const quad = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, quad);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
  const buffers = {
    leaf: gl.createBuffer(), leafShape: gl.createBuffer(), stem: gl.createBuffer(), stemShape: gl.createBuffer(),
  };
  for (const buffer of Object.values(buffers)) {
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, 192 * 16, gl.DYNAMIC_DRAW);
  }
  return { quad, buffers };
}

function makeTargets(gl) {
  const type = floatType(gl);
  return {
    type,
    mask: makeTarget(gl, gl.UNSIGNED_BYTE),
    emission: makeTarget(gl, type),
    blooms: Array.from({ length: 5 }, () => makeTarget(gl, type)),
  };
}

function bindQuad(gl, instancing, program, buffer) {
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  instancing.vertexAttribDivisorANGLE(program.position, 0);
  gl.enableVertexAttribArray(program.position);
  gl.vertexAttribPointer(program.position, 2, gl.FLOAT, false, 0, 0);
}

function bindInstance(gl, instancing, buffer, location) {
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.enableVertexAttribArray(location);
  gl.vertexAttribPointer(location, 4, gl.FLOAT, false, 0, 0);
  instancing.vertexAttribDivisorANGLE(location, 1);
}

function setWindowUniforms(gl, program, aspect, window) {
  gl.uniform2f(program.uniforms.uHalf, aspect / 2, 0.5);
  gl.uniform4fv(program.uniforms.uWindow, window);
  gl.uniform1f(program.uniforms.uWindowAngle, 28 * Math.PI / 180);
  gl.uniform1f(program.uniforms.uWindowOn, 1);
}

function hexToRgb(hex) {
  const value = Number.parseInt(hex.slice(1), 16);
  return [(value >> 16 & 255) / 255, (value >> 8 & 255) / 255, (value & 255) / 255];
}

function linearize(value) {
  return value <= 0.04045 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
}

/* 底色由 welcome-light.js 从 --bg 读出来传进 state，不再进设置；浅色/深色
   两个通道共用同一个值，所以合成底永远等于主区底色。 */
function colors(settings, theme, background) {
  return {
    background: hexToRgb(background),
    light: hexToRgb(settings.lightColors[theme]).map(linearize),
    shadow: hexToRgb(settings.shadowColors[theme]).map(linearize),
    tint: hexToRgb(settings.shadowColors[theme]),
  };
}

function resize(ctx, cssWidth, cssHeight) {
  const { gl, canvas } = ctx;
  ctx.width = Math.max(1, cssWidth);
  ctx.height = Math.max(1, cssHeight);
  ctx.aspect = ctx.width / ctx.height;
  const ratio = Math.min(window.devicePixelRatio || 1, 1.5, Math.sqrt(2600000 / (ctx.width * ctx.height)));
  canvas.width = Math.max(1, Math.round(ctx.width * ratio));
  canvas.height = Math.max(1, Math.round(ctx.height * ratio));
  resizeTarget(gl, ctx.mask, canvas.width, canvas.height);
  resizeTarget(gl, ctx.emission, canvas.width, canvas.height);
  let width = canvas.width;
  let height = canvas.height;
  for (const target of ctx.blooms) {
    width = Math.max(1, Math.round(width / 2));
    height = Math.max(1, Math.round(height / 2));
    resizeTarget(gl, target, width, height);
  }
}

function upload(ctx, model) {
  const { gl } = ctx;
  const entries = [[model.leafData, ctx.buffers.leaf], [model.leafShapeData, ctx.buffers.leafShape],
    [model.stemData, ctx.buffers.stem], [model.stemShapeData, ctx.buffers.stemShape]];
  for (const [data, buffer] of entries) {
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, data);
  }
}

function renderMask(ctx, state) {
  const { gl, instancing, programs, quad, buffers, mask } = ctx;
  gl.bindFramebuffer(gl.FRAMEBUFFER, mask.framebuffer);
  gl.viewport(0, 0, mask.width, mask.height);
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT);
  gl.enable(gl.BLEND);
  gl.blendEquation(ctx.blendMinmax ? ctx.blendMinmax.MAX_EXT : gl.FUNC_ADD);
  gl.blendFunc(gl.ONE, gl.ONE);
  const stem = programs.stem;
  gl.useProgram(stem.program);
  bindQuad(gl, instancing, stem, quad);
  bindInstance(gl, instancing, buffers.stem, stem.stem);
  bindInstance(gl, instancing, buffers.stemShape, stem.stemShape);
  gl.uniform2f(stem.uniforms.uHalf, ctx.aspect / 2, 0.5);
  instancing.drawArraysInstancedANGLE(gl.TRIANGLES, 0, 6, state.stemCount);
  const leaf = programs.leaf;
  gl.useProgram(leaf.program);
  bindQuad(gl, instancing, leaf, quad);
  bindInstance(gl, instancing, buffers.leaf, leaf.leaf);
  bindInstance(gl, instancing, buffers.leafShape, leaf.shape);
  gl.uniform2f(leaf.uniforms.uHalf, ctx.aspect / 2, 0.5);
  instancing.drawArraysInstancedANGLE(gl.TRIANGLES, 0, 6, state.leafCount);
  gl.disable(gl.BLEND);
}

function blurHorizontal(ctx) {
  const { gl, instancing, programs, quad, emission, blooms } = ctx;
  const program = programs.horizontal;
  gl.useProgram(program.program);
  bindQuad(gl, instancing, program, quad);
  gl.uniform1i(program.uniforms.uSource, 0);
  let source = emission;
  for (const target of blooms) {
    gl.bindFramebuffer(gl.FRAMEBUFFER, target.framebuffer);
    gl.viewport(0, 0, target.width, target.height);
    gl.bindTexture(gl.TEXTURE_2D, source.texture);
    gl.uniform2f(program.uniforms.uTexel, 1 / source.width, 1 / source.height);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    source = target;
  }
}

function blurVertical(ctx) {
  const { gl, instancing, programs, quad, blooms } = ctx;
  const program = programs.vertical;
  gl.useProgram(program.program);
  bindQuad(gl, instancing, program, quad);
  gl.uniform1i(program.uniforms.uSource, 0);
  gl.enable(gl.BLEND);
  gl.blendEquation(gl.FUNC_ADD);
  gl.blendFunc(gl.ONE, gl.ONE);
  for (let i = blooms.length - 1; i > 0; i -= 1) {
    const source = blooms[i];
    const target = blooms[i - 1];
    gl.bindFramebuffer(gl.FRAMEBUFFER, target.framebuffer);
    gl.viewport(0, 0, target.width, target.height);
    gl.bindTexture(gl.TEXTURE_2D, source.texture);
    gl.uniform2f(program.uniforms.uTexel, 1 / source.width, 1 / source.height);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
  }
  gl.disable(gl.BLEND);
}

function renderEmission(ctx, state, palette) {
  const { gl, instancing, programs, quad, mask, emission } = ctx;
  const program = programs.emission;
  gl.bindFramebuffer(gl.FRAMEBUFFER, emission.framebuffer);
  gl.viewport(0, 0, emission.width, emission.height);
  gl.useProgram(program.program);
  bindQuad(gl, instancing, program, quad);
  setWindowUniforms(gl, program, ctx.aspect, state.window);
  gl.activeTexture(gl.TEXTURE0);
  gl.bindTexture(gl.TEXTURE_2D, mask.texture);
  gl.uniform1i(program.uniforms.uMask, 0);
  gl.uniform3fv(program.uniforms.uLightColor, palette.light);
  gl.uniform3fv(program.uniforms.uShadowColor, palette.shadow);
  gl.uniform1f(program.uniforms.uSun, state.sun);
  gl.uniform1f(program.uniforms.uIntensity, 0.9);
  gl.drawArrays(gl.TRIANGLES, 0, 6);
}

function renderComposite(ctx, state, palette) {
  const { gl, instancing, canvas, programs, quad, emission, blooms } = ctx;
  const program = programs.composite;
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  gl.viewport(0, 0, canvas.width, canvas.height);
  gl.useProgram(program.program);
  bindQuad(gl, instancing, program, quad);
  gl.activeTexture(gl.TEXTURE0);
  gl.bindTexture(gl.TEXTURE_2D, emission.texture);
  gl.uniform1i(program.uniforms.uEmission, 0);
  gl.activeTexture(gl.TEXTURE1);
  gl.bindTexture(gl.TEXTURE_2D, blooms[0].texture);
  gl.uniform1i(program.uniforms.uBloom, 1);
  gl.uniform3fv(program.uniforms.uBackground, palette.background);
  gl.uniform2f(program.uniforms.uResolution, canvas.width, canvas.height);
  gl.uniform1f(program.uniforms.uBloomStrength, 0.36);
  gl.uniform1f(program.uniforms.uGrain, 0.25);
  gl.uniform1f(program.uniforms.uTime, state.elapsed);
  gl.drawArrays(gl.TRIANGLES, 0, 6);
  gl.activeTexture(gl.TEXTURE0);
}

function renderDark(ctx, state, palette) {
  renderEmission(ctx, state, palette);
  blurHorizontal(ctx);
  blurVertical(ctx);
  renderComposite(ctx, state, palette);
}

function renderLight(ctx, state, palette) {
  const { gl, instancing, canvas, programs, quad, mask } = ctx;
  const program = programs.shadow;
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  gl.viewport(0, 0, canvas.width, canvas.height);
  gl.useProgram(program.program);
  bindQuad(gl, instancing, program, quad);
  setWindowUniforms(gl, program, ctx.aspect, state.window);
  gl.uniform1f(program.uniforms.uWindowOn, 0);
  gl.activeTexture(gl.TEXTURE0);
  gl.bindTexture(gl.TEXTURE_2D, mask.texture);
  gl.uniform1i(program.uniforms.uMask, 0);
  gl.uniform3fv(program.uniforms.uBackground, palette.background);
  gl.uniform3fv(program.uniforms.uShadowTint, palette.tint);
  gl.uniform1f(program.uniforms.uSun, state.sun);
  gl.uniform1f(program.uniforms.uStrength, 1);
  gl.uniform1f(program.uniforms.uGrain, 0.25);
  gl.uniform1f(program.uniforms.uTime, state.elapsed);
  gl.drawArrays(gl.TRIANGLES, 0, 6);
}

function draw(ctx, model, state) {
  model.aspect = ctx.aspect;
  const result = geometry.update(model, state);
  upload(ctx, model);
  renderMask(ctx, result);
  /* 合成阶段要的 sun / window / 时间轴都由几何结果给出（lightState 里带 elapsed）；
     别再拿完整 state 顶替，两边少一个字段就会静默画成纯色。 */
  const palette = colors(state.settings, state.theme, state.background);
  if (state.theme === 'light') renderLight(ctx, result, palette);
  else renderDark(ctx, result, palette);
  ctx.frames += 1;
  return result;
}

function destroy(ctx) {
  const { gl } = ctx;
  gl.deleteBuffer(ctx.quad);
  for (const buffer of Object.values(ctx.buffers)) gl.deleteBuffer(buffer);
  for (const program of Object.values(ctx.programs)) gl.deleteProgram(program.program);
  for (const target of [ctx.mask, ctx.emission, ...ctx.blooms]) {
    gl.deleteTexture(target.texture);
    gl.deleteFramebuffer(target.framebuffer);
  }
}

function stats(ctx) {
  return {
    width: ctx.canvas.width, height: ctx.canvas.height,
    dpr: ctx.canvas.width / ctx.width, frames: ctx.frames, floatTargets: ctx.type !== ctx.gl.UNSIGNED_BYTE,
  };
}

function create(canvas) {
  const gl = canvas.getContext('webgl', {
    alpha: false, antialias: false, depth: false, stencil: false,
    powerPreference: 'high-performance', preserveDrawingBuffer: false,
  });
  if (!gl) throw new Error('WebGL 不可用');
  const instancing = gl.getExtension('ANGLE_instanced_arrays');
  if (!instancing) throw new Error('ANGLE_instanced_arrays 不可用');
  const resources = makeBuffers(gl);
  const targets = makeTargets(gl);
  const ctx = {
    gl, canvas, instancing, programs: makePrograms(gl),
    blendMinmax: gl.getExtension('EXT_blend_minmax'),
    quad: resources.quad, buffers: resources.buffers,
    mask: targets.mask, emission: targets.emission, blooms: targets.blooms, type: targets.type,
    width: 1, height: 1, aspect: 1, frames: 0,
  };
  return {
    resize: (width, height) => resize(ctx, width, height),
    draw: (model, state) => draw(ctx, model, state),
    destroy: () => destroy(ctx), stats: () => stats(ctx),
  };
}

G.welcomeLightRenderer = { create };
})(window.Garden);
