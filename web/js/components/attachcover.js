window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 视频缩略图 = 一张静图，和照片缩略图走同一条路：
//   /attachment/<id>/cover?w=96 → 后端有这张 JPEG 就直接发（几 KB、几十毫秒）
//   → 没有才由这里现场抽一帧、POST 同一地址回传落盘，从此所有视图 / 重启都立刻出图。
//
// AVI / MKV / HEVC 这类容器浏览器解不出来（<video> 直接 error），只有后端 ffmpeg
// 抽得出帧 —— 装了 imageio-ffmpeg 就走 GET 那一步，前端连抽帧都不用跑。
// 两边都拿不到才交给调用方的 onFail 画文字块，绝不把卡片留成空白。

const { el } = G.ui;

const FAILED = new Set();        // 这一会话里连后端都拿不到帧的，别再反复挂 <video>
const MAX_PARALLEL = 2;          // 同时解码两个：再多会把主线程和磁盘都拖住
let running = 0;
const queue = [];

function videoUrl(item, width) {
  return `/attachment/${encodeURIComponent(item.id || '')}/cover?w=${width}`;
}

function postUrl(item, width) {
  return `/attachment/${encodeURIComponent(item.id || '')}/cover?w=${width}`;
}

function extBlock(box, item) {
  box.appendChild(el('span', 'att-ext', (item.suffix || '视频').toUpperCase().slice(0, 4)));
}

/* 先当图片取（命中缓存就是一次普通 <img>），取不到再抽帧回传。
   onFail(box)：两边都没图时怎么收场——列表画 .att-ext 小字，正文卡片画 16:10 文字块。 */
function fill(box, item, width, onFail) {
  const img = el('img');
  img.alt = '';
  img.decoding = 'async';
  img.loading = 'lazy';          // 和 fillThumb 一样靠原生懒加载，不自己算视口
  box.classList.add('loading');
  const badge = el('span', 'att-play', '▶');
  badge.title = '视频';
  box.appendChild(img);
  box.appendChild(badge);
  let phase = 'probe';           // probe 等缓存图 / shot 抽帧中 / done 定格
  const ready = () => {
    if (phase === 'done') return;
    phase = 'done';
    box.classList.remove('loading');
    box.classList.add('ready');
  };
  const fail = () => {
    if (phase === 'done') return;
    phase = 'done';
    box.classList.remove('loading', 'ready');
    img.remove();
    badge.remove();
    if (onFail) onFail(box);
    else extBlock(box, item);
  };
  img.addEventListener('load', ready);
  img.addEventListener('error', () => {
    if (phase !== 'probe') return;
    if (FAILED.has(String(item.id))) return fail();
    phase = 'shot';
    enqueue(item, width, (blob) => {
      if (!blob) {
        FAILED.add(String(item.id));
        return fail();
      }
      img.src = URL.createObjectURL(blob);
      ready();
      upload(item, width, blob);          // 存不上也不影响这一屏
    });
  });
  requestAnimationFrame(() => { if (img.isConnected) img.src = videoUrl(item, width); });
}

function enqueue(item, width, done) {
  queue.push({ item, width, done });
  pump();
}

function pump() {
  while (running < MAX_PARALLEL && queue.length) {
    const job = queue.shift();
    running += 1;
    shoot(job.item, job.width, (blob) => {
      running -= 1;
      job.done(blob);
      pump();
    });
  }
}

/* 挂一个离屏 <video> 停在 #t=0.1。不插进文档：只是借解码器，画布能直接 drawImage。 */
function shoot(item, width, done) {
  const video = el('video');
  video.muted = true;
  video.playsInline = true;
  video.preload = 'metadata';    // 必须是 metadata：none 时拿到 src 也不解码
  video.tabIndex = -1;
  let closed = false;
  let timer = 0;
  const finish = (blob) => {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    video.removeAttribute('src');
    video.load();                // 立刻松掉解码器，不然一屏十几个视频都占着
    done(blob);
  };
  const grab = () => {
    if (closed) return;
    if (!video.videoWidth) return finish(null);   // 只有音轨 / 编码解不出：0×0
    finish(capture(video, width));
  };
  timer = setTimeout(() => finish(null), 9000);
  video.addEventListener('error', () => finish(null));
  video.addEventListener('loadeddata', grab);
  video.addEventListener('seeked', grab);                          // #t=0.1 到位才有画面
  video.addEventListener('loadedmetadata', () => setTimeout(grab, 1200));
  video.src = `/attachment/${encodeURIComponent(item.id || '')}#t=0.1`;
}

/* 抽出来的帧压成 JPEG（几 KB）。toDataURL 是同步的，省掉 toBlob 的回调层级 */
function capture(video, width) {
  const w = Math.min(width, video.videoWidth) || width;
  const h = Math.round((w * video.videoHeight) / video.videoWidth) || w;
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  canvas.getContext('2d').drawImage(video, 0, 0, w, h);
  const data = canvas.toDataURL('image/jpeg', 0.82);
  const bin = atob(data.split(',')[1]);
  const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) buf[i] = bin.charCodeAt(i);
  return new Blob([buf], { type: 'image/jpeg' });
}

function upload(item, width, blob) {
  fetch(postUrl(item, width), {
    method: 'POST',
    body: blob,
    headers: { 'Content-Type': 'image/jpeg' },
  }).then((res) => res.json()).catch(() => {});   // 回传失败下次再抽一次，不弹错
}

/* 只抽一帧回 blob，不碰 DOM——给白板视频卡这类「自己管 <img>」的调用方用。
   后端封面 GET 404（还没缓存）时接上这一路；抽到顺手回传落盘，下次就走 GET 了。 */
function frame(item, width, done) {
  enqueue(item, width, (blob) => {
    if (blob) upload(item, width, blob);
    done(blob);
  });
}

G.attachcover = { fill, videoUrl, postUrl, frame, failed: FAILED };
})(window.Garden);
