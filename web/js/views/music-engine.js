window.Garden = window.Garden || {};
(function (G) {
'use strict';

const MODES = ['order', 'shuffle', 'loop'];
const MODE_LABEL = { order: '顺序播放', shuffle: '随机播放', loop: '循环播放' };

class MusicEngine {
  constructor(audio, onEvent) {
    this.audio = audio;
    this.onEvent = onEvent || function () {};
    this.queue = [];
    this.index = -1;
    this.mode = 'order';
    this.source = { id: '', name: '整个曲库' };
    this.volume = 0.64;
    this.intent = false;
    this.failedIds = new Set();
    this.seekHandler = null;
    this.pendingPos = 0;        // 元数据到前先记住要落的位置，快照时间照它读（别显示/存档成 0）
    this.playToken = 0;
    this.handlers = {};
    /* 随机播放用「洗好的牌」而不是每次现摇：同一轮里不会重复，也不会原地打转。
       history 记真实播放顺序，prev 才回得到「上一首真的放的」。 */
    this.order = [];
    this.history = [];
    this.audio.preload = 'metadata';
    this.bind();
  }

  bind() {
    const on = (name, fn) => {
      this.handlers[name] = fn;
      this.audio.addEventListener(name, fn);
    };
    on('loadedmetadata', () => this.emit('change'));
    on('timeupdate', () => this.emit('change'));
    on('play', () => this.emit('change'));
    on('pause', () => this.emit('change'));
    on('ended', () => { this.next(); this.emit('save'); });
    on('error', () => this.handleError());
  }

  emit(type) {
    this.onEvent({ type: type, snapshot: this.snapshot() });
  }

  snapshot() {
    const track = this.queue[this.index] || null;
    const known = this.audio && isFinite(this.audio.duration) ? this.audio.duration : 0;
    return {
      track: track,
      playing: !!(this.audio && !this.audio.paused && !this.audio.ended),
      time: this.pendingPos > 0 ? this.pendingPos : (this.audio ? this.audio.currentTime || 0 : 0),
      duration: known || (track && track.duration) || 0,
      mode: this.mode,
      volume: this.audio ? this.audio.volume : this.volume,
      position: this.index + 1,
      count: this.queue.length
    };
  }

  list() { return this.queue.slice(); }
  track() { return this.queue[this.index] || null; }
  wantsPlay() { return this.intent; }

  clearSeek() {
    if (this.seekHandler && this.audio) {
      this.audio.removeEventListener('loadedmetadata', this.seekHandler);
    }
    this.seekHandler = null;
    this.pendingPos = 0;
  }

  seekAfterLoad(pos, after) {
    if (!this.audio) return;
    this.clearSeek();
    this.pendingPos = Math.max(0, Number(pos) || 0);
    const apply = () => {
      this.seekHandler = null;
      this.pendingPos = 0;
      const total = isFinite(this.audio.duration) ? this.audio.duration : 0;
      let at = Math.max(0, Math.min(pos, total || pos));
      if (total && at > total - 0.5) at = 0;
      try { this.audio.currentTime = at; } catch (err) { /* 元数据未就绪 */ }
      this.emit('change');
      if (after) after();
    };
    this.seekHandler = apply;
    if (this.audio.readyState >= 1) apply();
    else this.audio.addEventListener('loadedmetadata', apply, { once: true });
  }

  startPlay() {
    if (!this.audio) return;
    const token = ++this.playToken;
    this.intent = true;
    const p = this.audio.play();
    if (p && p.catch) p.catch((err) => {
      if (token !== this.playToken) return;
      /* 自动播放被拦（点播发生在另一个窗口时手势传不过来）：意图是用户真的想播，
         不能清掉，否则跳下一首也停在暂停，得让他知道点一下就行。 */
      if (err && err.name === 'NotAllowedError') {
        this.onEvent({ type: 'notice', message: '浏览器拦了自动播放，点一下播放键继续', id: '' });
        return;
      }
      this.intent = false;
      this.emit('change');
    });
  }

  softPause() {
    if (!this.audio) return;
    this.playToken += 1;
    if (!this.audio.paused) this.audio.pause();
    this.emit('save');
  }

  load(list, index, source, options) {
    const opts = options || {};
    this.queue = (list || []).filter((t) => t && t.id);
    this.index = this.queue.length ? Math.max(0, Math.min(Number(index) || 0, this.queue.length - 1)) : -1;
    this.source = source || { id: '', name: '整个曲库' };
    this.intent = !!opts.intent;
    this.failedIds = new Set();
    this.history = [];
    this.order = [];
    this.playToken += 1;
    this.clearSeek();
    if (this.audio) {
      this.audio.pause();
      this.audio.removeAttribute('src');
      this.audio.load();
    }
    if (this.index >= 0) {
      this.prepare(this.index);
      const pos = Math.max(0, Number(opts.position) || 0);
      if (pos > 0) this.seekAfterLoad(pos, () => { if (opts.play) this.startPlay(); });
      else if (opts.play) this.startPlay();
    }
    this.emit('queue');
    this.emit('change');
  }

  setQueue(list, source) {
    this.load(list, 0, source || this.source, { play: false, position: 0, intent: false });
  }

  /* 显式清空（关闭正在播放的歌单标签）：停播、清队列，来源回到默认空态；
     存档侧的清理（状态 / 会话 / 默认来源）在 music-player 的 clear 命令里做。 */
  clear() {
    this.load([], -1, { id: '', name: '整个曲库' }, { play: false, position: 0, intent: false });
    this.emit('save');
  }

  prepare(i) {
    if (!this.audio || i < 0 || i >= this.queue.length) return;
    this.playToken += 1;
    this.index = i;
    this.clearSeek();
    this.audio.src = '/music/' + encodeURIComponent(this.queue[i].id);
    this.audio.load();
    try { this.audio.currentTime = 0; } catch (err) { /* 元数据未就绪 */ }
    this.emit('change');
  }

  playAt(i) {
    if (i < 0 || i >= this.queue.length) return;
    if (this.index >= 0 && this.index !== i) {
      this.history.push(this.index);
      if (this.history.length > 200) this.history.shift();
    }
    this.goTo(i);
  }

  /* 切换曲目的唯一入口：先挡住浏览器解不了的格式（wma/aiff 仍收在曲库里），
     再装源播放。playAt 之外的地方都该走这里，免得绕开格式判定。 */
  goTo(i) {
    const track = this.queue[i];
    if (track && track.playable === false) {
      const id = String(track.id);
      if (!this.failedIds.has(id)) {
        this.failedIds.add(id);
        this.onEvent({ type: 'notice', id: id,
          message: '「' + (track.title || track.rel || '这首') + '」的格式浏览器解不了，换首 mp3 试试' });
      }
      if (this.failedIds.size >= this.queue.length) {
        this.playToken += 1;
        if (this.audio) this.audio.pause();
        this.intent = false;
        this.emit('change');
        this.emit('save');
        return;
      }
      this.next();
      return;
    }
    this.prepare(i);
    this.startPlay();
    this.emit('change');
  }

  /* 洗一副牌：当前这首压到牌堆顶，下一张一定不是它，一轮里也不会重复。 */
  rebuildShuffle() {
    const n = this.queue.length;
    const order = [];
    for (let i = 0; i < n; i += 1) order.push(i);
    for (let i = n - 1; i > 0; i -= 1) {
      const j = Math.floor(Math.random() * (i + 1));
      const tmp = order[i];
      order[i] = order[j];
      order[j] = tmp;
    }
    if (this.index >= 0 && this.index < n) {
      const at = order.indexOf(this.index);
      if (at > 0) {
        order[at] = order[0];
        order[0] = this.index;
      }
    }
    this.order = order;
  }

  nextIndex() {
    if (!this.queue.length) return -1;
    if (this.mode === 'shuffle') {
      if (this.queue.length === 1) return 0;
      if (this.order.length !== this.queue.length) this.rebuildShuffle();
      const at = this.order.indexOf(this.index);
      if (at < 0) {
        this.rebuildShuffle();
        return this.order[0] === this.index ? this.order[1] : this.order[0];
      }
      if (at + 1 < this.order.length) return this.order[at + 1];
      this.rebuildShuffle();                 // 一轮放完：重新洗，接着放
      return this.order[0] === this.index ? this.order[1] : this.order[0];
    }
    if (this.index + 1 < this.queue.length) return this.index + 1;
    return this.mode === 'loop' ? 0 : -1;
  }

  next() {
    const i = this.nextIndex();
    if (i < 0) {
      this.playToken += 1;
      if (this.audio) this.audio.pause();
      this.intent = false;
      this.emit('change');
      this.emit('save');
      return;
    }
    this.playAt(i);
  }

  prev() {
    if (!this.queue.length) return;
    const last = this.history.pop();
    if (last !== undefined && last >= 0 && last < this.queue.length) {
      this.goTo(last);
      return;
    }
    this.goTo((this.index - 1 + this.queue.length) % this.queue.length);
  }

  toggle(on) {
    if (!this.audio || this.index < 0) return;
    if (on === undefined) on = this.audio.paused;
    this.intent = !!on;
    if (on) this.startPlay();
    else {
      this.playToken += 1;
      this.audio.pause();
      this.emit('save');
    }
    this.emit('change');
  }

  setMode(value) {
    if (MODES.indexOf(value) < 0) return;
    this.mode = value;
    if (value === 'shuffle') this.rebuildShuffle();
    this.emit('change');
    this.emit('save');
  }

  cycleMode() { this.setMode(MODES[(MODES.indexOf(this.mode) + 1) % MODES.length]); }

  seek(value) {
    if (!this.audio || !isFinite(this.audio.duration)) return;
    this.pendingPos = 0;
    this.audio.currentTime = Math.max(0, Math.min(this.audio.duration, Number(value) || 0));
    this.emit('change');
    this.emit('save');
  }

  setVolume(value) {
    this.volume = Math.max(0, Math.min(1, Number(value) || 0));
    if (this.audio) this.audio.volume = this.volume;
    this.emit('change');
    this.emit('save');
  }

  updateTrack(id, patch) {
    const i = this.queue.findIndex((t) => String(t.id) === String(id));
    if (i < 0) return false;
    this.queue[i] = Object.assign({}, this.queue[i], patch || {});
    this.emit('queue');
    this.emit('change');
    return true;
  }

  dropTrack(id) {
    const i = this.queue.findIndex((t) => String(t.id) === String(id));
    if (i < 0) return false;
    const current = i === this.index;
    const playing = !!(this.audio && !this.audio.paused && !this.audio.ended);
    this.queue.splice(i, 1);
    /* 历史里存的是下标：删掉一条后，大于它的都要前移，等于它的直接作废，
       否则 prev 会指到「删完之后站到那个位置上的另一首」。 */
    this.history = this.history
      .filter((x) => x !== i)
      .map((x) => (x > i ? x - 1 : x));
    if (!this.queue.length) {
      this.index = -1;
      this.intent = false;
      this.playToken += 1;
      if (this.audio) {
        this.audio.pause();
        this.audio.removeAttribute('src');
        this.audio.load();
      }
      this.emit('queue');
      this.emit('change');
      return true;
    }
    if (i < this.index) this.index -= 1;
    if (!current) { this.emit('queue'); return true; }
    const at = Math.min(this.index, this.queue.length - 1);
    if (playing) this.playAt(at);
    else this.load(this.queue, at, this.source, { play: false, position: 0, intent: false });
    this.emit('queue');
    return true;
  }

  handleError() {
    const cur = this.track();
    if (!cur) return;
    const id = String(cur.id);
    if (this.failedIds.has(id)) return;
    this.failedIds.add(id);
    const online = !!cur.online;
    /* 队列里还有别的歌就自动跳过。在线搜索里原版大多拿不到音频，
       让用户对着停住的那一首反复点，是最差的体验。
       notice 带上 id：页面拿到就知道是哪一行该灰掉。 */
    if (online && this.failedIds.size < this.queue.length) {
      this.onEvent({ type: 'notice', message: '这首拿不到音频（版权限制），已跳到下一首',
                     id: id });
      this.next();
      return;
    }
    if (this.failedIds.size >= this.queue.length) {
      if (this.audio) this.audio.pause();
      this.intent = false;
      this.onEvent({ type: 'notice', message: online
        ? '这一页在线歌都拿不到音频，换个关键词或试试翻唱版'
        : '歌曲都读不到，可能换了位置或没有权限，去音乐库重新扫描吧', id: online ? id : '' });
      this.emit('change');
      this.emit('save');
      return;
    }
    this.onEvent({ type: 'notice', message: '这首歌读不到，跳到下一首' });
    this.next();
  }

  destroy() {
    this.playToken += 1;
    this.clearSeek();
    if (this.audio) {
      this.audio.pause();
      this.audio.removeAttribute('src');
      this.audio.load();
    }
    Object.keys(this.handlers).forEach((name) => {
      this.audio.removeEventListener(name, this.handlers[name]);
    });
    this.handlers = {};
    if (this.audio && this.audio.parentNode) this.audio.parentNode.removeChild(this.audio);
  }
}

G.MusicEngine = MusicEngine;
G.MusicEngine.MODES = MODES;
G.MusicEngine.MODE_LABEL = MODE_LABEL;
})(window.Garden);
