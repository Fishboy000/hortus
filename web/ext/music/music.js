/* 音乐管理页主控。独立文档，走原生 fetch('/api/music_*')，与 compress/stats 同口径。
   播放能力复用主应用共享播放器，管理操作仍只走本页接口。 */
(function () {
  'use strict';

  // ---- 收藏跨窗口同步（同源 localStorage；storage 事件只在「别的文档」触发） ----
  const FAV_SYNC_KEY = 'dg-music-fav-sync';
  // 可能改变收藏集合的写操作（加/摘、改名换 id、删曲），成功后广播一次
  const FAV_SYNC_APIS = {
    music_favorite_set: 1,
    music_playlist_add: 1,
    music_playlist_remove: 1,
    music_playlist_import_folder: 1,
    music_playlist_delete: 1,
    music_track_delete: 1,
    music_track_rename: 1
  };
  function favBroadcast() {
    try { localStorage.setItem(FAV_SYNC_KEY, Date.now() + ':' + Math.random()); }
    catch (e) { /* 存不了就只靠下次刷新 */ }
  }

  // ---- API ----
  async function api(name, params, quiet) {
    try {
      const res = await fetch('/api/' + name, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params || {})
      });
      const payload = await res.json();
      if (payload && payload.ok === true) {
        if (FAV_SYNC_APIS[name]) favBroadcast();
        return payload.data;
      }
      throw Error((payload && payload.error && payload.error.message) || '接口失败');
    } catch (e) {
      if (!quiet) toast(e.message || '请求失败');
      throw e;
    }
  }

  // ---- DOM 简写 ----
  const $ = (id) => document.getElementById(id);
  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  let toastTimer = null;
  function toast(msg) {
    hideBubble();                          /* 两条提示落在同一个位置，新来的先掀掉气泡 */
    const t = $('toast');
    t.textContent = msg;
    t.classList.add('on');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove('on'), 2200);
  }
  /* 「这首拿不到音频」专用的气泡：贴着迷你播放器弹，比全站 toast 更贴题。
     连续跳歌时重开一次动画，6 秒后自己走；不吃点击，不挡播放器上的按钮。 */
  let bubbleTimer = null;
  function hideBubble() {
    const t = $('mpBubble');
    if (!t || t.hidden) return;
    clearTimeout(bubbleTimer);
    t.classList.remove('on');
    t.hidden = true;
  }
  /* 节点不依赖 HTML：万一页面还是旧缓存（没有 #mpBubble），这里自己补一个。
     挂在播放器里才跟着播放器走；连播放器都没有就退回 fixed 贴在底部上方。 */
  function bubbleNode() {
    let t = $('mpBubble');
    if (t) return t;
    const host = $('miniPlayer') || document.body;
    t = el('div', 'mp-bubble');
    t.id = 'mpBubble';
    t.setAttribute('role', 'status');
    t.setAttribute('aria-live', 'polite');
    if (host === document.body) {
      t.style.position = 'fixed';
      t.style.bottom = '96px';
    }
    host.insertBefore(t, host.firstChild);
    return t;
  }
  function bubble(msg) {
    if (!msg) return;
    const t = bubbleNode();
    const older = $('toast');
    older.classList.remove('on');          /* 两条提示同一个位置：气泡接管这条 */
    clearTimeout(toastTimer);
    t.textContent = msg;
    t.hidden = false;
    t.classList.remove('on');
    void t.offsetWidth;                    /* 强制重排，让动画从头播 */
    t.classList.add('on');
    clearTimeout(bubbleTimer);
    bubbleTimer = setTimeout(() => {
      t.classList.remove('on');
      bubbleTimer = setTimeout(() => { t.hidden = true; }, 220);
    }, 6000);
  }
  function fmtDur(sec) {
    const s = Math.max(0, Math.round(sec || 0));
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  }

  // ---- 轻量右键菜单（口径照主应用 ctxmenu：菜单项 hot/danger、点外部/Esc 收起） ----
  let ctxMenu = null;
  function closeMenu() {
    if (ctxMenu) { ctxMenu.remove(); ctxMenu = null; }
  }
  function openMenu(x, y, items) {
    closeMenu();
    const m = el('div', 'mctx');
    items.forEach((it) => {
      if (it.sep) { m.appendChild(el('div', 'mctx-sep')); return; }
      const row = el('div', 'mctx-item' + (it.danger ? ' danger' : ''));
      row.appendChild(el('span', 'mctx-label', it.label));
      row.onclick = () => { closeMenu(); it.act(); };
      m.appendChild(row);
    });
    document.body.appendChild(m);
    m.style.left = Math.max(4, Math.min(x, window.innerWidth - m.offsetWidth - 6)) + 'px';
    m.style.top = Math.max(4, Math.min(y, window.innerHeight - m.offsetHeight - 6)) + 'px';
    ctxMenu = m;
  }
  document.addEventListener('pointerdown', (e) => {
    if (ctxMenu && !ctxMenu.contains(e.target)) closeMenu();
  }, true);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeMenu(); });

  // ---- 改名输入（返回 Promise<string|null>） ----
  function askText(title, initial) {
    return new Promise((resolve) => {
      const mask = el('div', 'dlg-mask');
      const box = el('div', 'dlg');
      box.appendChild(el('div', 'dlg-title', title));
      const input = el('input', 'dlg-input');
      input.type = 'text';
      input.value = initial || '';
      box.appendChild(input);
      const btns = el('div', 'dlg-btns');
      const cancel = el('button', 'ghost', '取消');
      const ok = el('button', 'solid', '确定');
      btns.appendChild(cancel);
      btns.appendChild(ok);
      box.appendChild(btns);
      mask.appendChild(box);
      document.body.appendChild(mask);
      let done = false;
      const finish = (v) => { if (!done) { done = true; mask.remove(); resolve(v); } };
      cancel.onclick = () => finish(null);
      ok.onclick = () => finish(input.value.trim() || null);
      input.onkeydown = (e) => {
        if (e.key === 'Enter') { e.preventDefault(); finish(input.value.trim() || null); }
        if (e.key === 'Escape') { e.preventDefault(); finish(null); }
      };
      mask.onclick = (e) => { if (e.target === mask) finish(null); };
      input.focus();
      input.select();
    });
  }

  // ---- 右键动作 ----
  async function renamePlaylist(p) {
    const name = await askText('重命名歌单', p.name);
    if (!name) return;
    try {
      const apiName = p.online ? 'music_online_playlist_rename' : 'music_playlist_rename';
      await api(apiName, { id: p.id, name: name });
      toast('已改名');
      loadPlaylists();
    } catch (e) { /* toast 已在 api */ }
  }
  async function dropPlaylist(p) {
    try {
      const apiName = p.online ? 'music_online_playlist_unpin' : 'music_playlist_delete';
      await api(apiName, { id: p.id });
      if (state.current === p.id) state.current = null;
      toast('已移除歌单');
      loadPlaylists();
    } catch (e) { /* toast 已在 api */ }
  }
  async function renameTrack(t) {
    const stem = (t.rel || '').split('/').pop().replace(/\.[^.]+$/, '');
    const name = await askText('重命名歌曲（磁盘文件同步改名）', t.title || stem);
    if (!name) return;
    try {
      await api('music_track_rename', { id: t.id, name: name });
      toast('已改名：文件与歌单引用同步完成');
      loadTracks($('search').value);
      if (state.current) loadDetail(state.current);
    } catch (e) { /* toast 已在 api */ }
  }
  async function dropFromPlaylist(plId, t) {
    await api('music_playlist_remove', { id: plId, track_id: t.id });
    toast('已从歌单移除');
    loadDetail(plId);
    loadPlaylists();
  }

  // ---- 收藏：写入后端内置的「收藏」歌单 ----
  function isStarred(t) { return !!(t && t.favorite); }
  async function toggleFavorite(t) {
    const liked = !isStarred(t);
    const params = { id: t.id, liked: liked };
    /* 在线收藏（只出现在收藏歌单里）也带上元数据，后端据此重存 online_tracks。 */
    if (t.online) params.track = { id: t.id, title: t.title || '', artist: t.artist || '',
      album: t.album || '', duration: Number(t.duration) || 0, fee: Number(t.fee) || 0 };
    try {
      await api('music_favorite_set', params);
      toast(liked ? '已收藏到「收藏」歌单' : '已取消收藏');
      loadTracks($('search').value);
      if (state.current || state.playlists.length) loadPlaylists();
    } catch (e) { /* toast 已在 api */ }
  }

  // ---- 通用弹层骨架：点遮罩 / Esc 关闭，关闭后回调 onClose ----
  function overlay(title, onClose) {
    const mask = el('div', 'dlg-mask');
    const box = el('div', 'dlg');
    box.appendChild(el('div', 'dlg-title', title));
    mask.appendChild(box);
    document.body.appendChild(mask);
    let closed = false;
    function close() {
      if (closed) return;
      closed = true;
      mask.remove();
      document.removeEventListener('keydown', onKey, true);
      if (onClose) onClose();
    }
    function onKey(e) {
      if (e.key === 'Escape') { e.preventDefault(); close(); }
    }
    mask.onclick = (e) => { if (e.target === mask) close(); };
    document.addEventListener('keydown', onKey, true);
    return { box: box, close: close };
  }

  function askConfirm(title, message, okLabel) {
    return new Promise((resolve) => {
      let ok = false;
      const dlg = overlay(title, () => resolve(ok));
      dlg.box.appendChild(el('div', 'dlg-msg', message));
      const btns = el('div', 'dlg-btns');
      const cancel = el('button', 'ghost', '取消');
      const yes = el('button', 'solid danger', okLabel || '确定');
      cancel.onclick = dlg.close;
      yes.onclick = () => { ok = true; dlg.close(); };
      btns.appendChild(cancel);
      btns.appendChild(yes);
      dlg.box.appendChild(btns);
      yes.focus();
    });
  }

  // ---- 删歌：本地文件与索引/歌单引用一起清 ----
  async function deleteTrack(t) {
    const ok = await askConfirm('删除歌曲',
      '将删除《' + (t.title || t.rel) + '》，本地文件一并删除，无法恢复。', '删除');
    if (!ok) return;
    try {
      await api('music_track_delete', { id: t.id });
      toast('已删除：本地文件与歌单引用同步清理');
      loadTracks($('search').value);
      loadPlaylists();
    } catch (e) { /* toast 已在 api */ }
  }

  // ---- 定位文件：交给系统文件管理器选中这首歌（成功不弹提示，失败才报） ----
  async function revealTrack(t) {
    try {
      await api('music_track_reveal', { id: t.id });
    } catch (e) { /* toast 已在 api 里 */ }
  }

  // ---- 移动 / 加入歌单：先加目标再摘来源，任一步失败都不会把歌弄丢 ----
  async function moveTrack(t, fromId, toId) {
    try {
      await api('music_playlist_add', { id: toId, track_id: t.id });
      if (fromId) await api('music_playlist_remove', { id: fromId, track_id: t.id });
      toast(fromId ? '已移动到歌单' : '已加入歌单');
      loadPlaylists();
    } catch (e) { /* toast 已在 api */ }
  }

  /* 歌单内上/下移一格：整份 id 顺序回传，后端只按给定顺序重排已有条目。 */
  async function moveInPlaylist(list, i, delta, plId) {
    const j = i + delta;
    if (j < 0 || j >= list.length) return;
    const ids = list.map((x) => x.id);
    const moved = ids[i];
    ids.splice(i, 1);
    ids.splice(j, 0, moved);
    try {
      await api('music_playlist_reorder', { id: plId, track_ids: ids });
      const item = list[i];
      list.splice(i, 1);
      list.splice(j, 0, item);
      renderDetailRows();
    } catch (e) { /* toast 已在 api */ }
  }

  // ---- 歌单选择器：曲库=加入歌单；歌单内=移除当前 / 移动到其它歌单 ----
  async function openPlaylistPicker(t, fromPlId) {
    let playlists;
    try {
      playlists = (await api('music_playlists', {})).playlists || [];
    } catch (e) { return; }
    const member = {};
    playlists.forEach((p) => { member[p.id] = (p.tracks || []).indexOf(t.id) >= 0; });
    const dlg = overlay(fromPlId ? '移动歌曲' : '加入歌单');
    dlg.box.appendChild(el('div', 'dlg-msg',
      (fromPlId ? '当前歌单中的《' : '《') + (t.title || t.rel) + '》'));
    const list = el('div', 'dlg-list');
    dlg.box.appendChild(list);
    if (fromPlId) {
      const row = el('div', 'dlg-item danger');
      row.appendChild(el('span', 'nm', '从当前歌单移除'));
      row.onclick = () => { dlg.close(); dropFromPlaylist(fromPlId, t); };
      list.appendChild(row);
      list.appendChild(el('div', 'dlg-sep'));
    }
    if (!playlists.length) {
      list.appendChild(el('div', 'empty', '还没有歌单'));
    }
    playlists.forEach((p) => {
      if (p.id === fromPlId) return;
      // 「移动」语境下不把收藏当目标（收藏另有菜单项，且移出原歌单不是收藏语义）
      if (fromPlId && p.fav) return;
      const joined = member[p.id];
      const row = el('div', 'dlg-item' + (joined ? ' off' : ''));
      row.appendChild(el('span', 'nm', p.name));
      row.appendChild(el('span', 'tag', joined ? '已在歌单' : (fromPlId ? '移动到此' : '加入')));
      if (!joined) row.onclick = () => { dlg.close(); moveTrack(t, fromPlId, p.id); };
      list.appendChild(row);
    });
    const btns = el('div', 'dlg-btns');
    const cancel = el('button', 'ghost', '取消');
    cancel.onclick = dlg.close;
    btns.appendChild(cancel);
    dlg.box.appendChild(btns);
  }

  // ---- 歌曲右键菜单：曲库与歌单共用一套，只有歌单选择器的上下文不同 ----
  // isFav：当前在「收藏」歌单里——收藏是自动归集，选歌单只做加入，不做移出。
  function songMenu(t, plId, isFav) {
    /* 在线收藏行（收藏歌单里带 online 标记）：不入曲库，只有收藏 / 取消收藏有意义。 */
    if (t && t.online) {
      return [{ label: isStarred(t) ? '取消收藏歌曲' : '收藏歌曲', act: () => toggleFavorite(t) }];
    }
    return [
      { label: isStarred(t) ? '取消收藏歌曲' : '收藏歌曲', act: () => toggleFavorite(t) },
      { label: '移动到歌单…', act: () => openPlaylistPicker(t, isFav ? null : (plId || null)) },
      { label: '重命名（同步本地文件）', act: () => renameTrack(t) },
      { label: '在文件管理器中打开', act: () => revealTrack(t) },
      { sep: true },
      { label: '删除歌曲（同步删除本地文件）', danger: true, act: () => deleteTrack(t) }
    ];
  }

  // ---- 歌单右键菜单：保持原有两项 ----
  function playlistMenu(p) {
    return [
      { label: '改名', act: () => renamePlaylist(p) },
      { label: '移除歌单', danger: true, act: () => dropPlaylist(p) }
    ];
  }

  // ---- 状态 ----
  let detailSeq = 0;     // 歌单详情请求序号：连点两个歌单只认最后一次
  let onlineOpenSeq = 0; // 在线歌单打开序号：慢响应不覆盖后来打开的歌单
  const state = {
    tracks: [], total: 0, playlists: [], current: null, dirs: [], detail: null, online: [],
    onlineMode: 'song',    // 在线页的两种搜法：单曲 / 歌单
    onlinePlaylists: [],   // 歌单搜索结果
    onlinePlaylist: null,  // 正在看的在线歌单（null = 还在结果列表）
    onlineCached: false,   // 当前详情来自本地缓存（后端快照 / 浏览器缓存）
    onlineStale: false,    // 当前详情是旧快照，后台正在静默校验
    pinnedOnline: [],      // 已固定的在线歌单（星标 + 本地快照；算默认来源）
    imported: new Set(),   // 已入库的在线 id：搜索结果重建时按钮不回退，免得重复下载
    badOnline: new Set(),  // 实际验证过拿不到音频的在线 id：行灰掉，避免反复点
    settings: { download_dir: '', search_limit: 20, name_format: 'artist-title' },
    player: { track: null, playing: false, time: 0, duration: 0, mode: 'order', volume: 0.64, position: 0, count: 0 }
  };

  // ---- 共享播放器 ----
  function musicPlayer() { return window.Garden && window.Garden.musicPlayer; }
  function playerError(e) { toast((e && e.message) || '播放器操作失败'); }
  function sameTrack(a, b) { return !!(a && b && String(a.id) === String(b.id)); }
  async function playTracks(tracks, index, source) {
    const player = musicPlayer();
    if (!player) { toast('播放器未加载'); return; }
    if (!tracks || !tracks.length) { toast('没有可播放的曲目'); return; }
    try { await player.playList(tracks, index, source); }
    catch (e) { playerError(e); }
  }
  async function shuffleTracks(tracks, source) {
    const player = musicPlayer();
    if (!player) { toast('播放器未加载'); return; }
    if (!tracks || !tracks.length) { toast('没有可播放的曲目'); return; }
    try {
      await player.setMode('shuffle');
      await playTracks(tracks, 0, source);
    } catch (e) { playerError(e); }
  }
  function activateTrack(t, tracks, index, source) {
    const player = musicPlayer();
    if (!player) { toast('播放器未加载'); return; }
    if (sameTrack(player.track(), t)) {
      Promise.resolve(player.toggle()).catch(playerError);
      return;
    }
    /* 已经在当前队列里（比如正放着纯音乐歌单，又点回它里面的一首）：原地切，
       别把整条队列重装一遍——那会把来源顺手换成这里列表的「整个曲库」。 */
    const cur = player.list ? player.list().findIndex((x) => String(x.id) === String(t.id)) : -1;
    if (cur >= 0) {
      Promise.resolve(player.playAt(cur)).catch(playerError);
      return;
    }
    playTracks(tracks, index, source);
  }

  // ---- 标签切换 ----
  function initTabs() {
    const bar = $('tabbar');
    const pill = $('pill');
    const current = () => bar.querySelector('.tab.on');
    function move(btn) {
      if (!btn) return;
      pill.style.width = btn.offsetWidth + 'px';
      pill.style.translate = (btn.offsetLeft - 3) + 'px 0';
    }
    bar.addEventListener('click', (e) => {
      const btn = e.target.closest('.tab');
      if (!btn) return;
      bar.querySelectorAll('.tab').forEach((b) => b.classList.toggle('on', b === btn));
      document.querySelectorAll('.pane').forEach((p) =>
        p.classList.toggle('on', p.id === 'pane-' + btn.dataset.pane));
      move(btn);
      if (btn.dataset.pane === 'dir') loadDirs();
      if (btn.dataset.pane === 'pl') loadPlaylists();
      if (btn.dataset.pane === 'online' && !state.online.length) renderOnline();
    });
    // 滑块要跟着实际几何走：字体晚到会改按钮宽度，窗口/侧栏变化会挪位置。
    requestAnimationFrame(() => move(current()));
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(() => move(current()));
    }
    let resizeTimer = null;
    window.addEventListener('resize', () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => move(current()), 80);
    });
  }

  // ---- 曲库 ----
  /* 分页载入：一次 1000 首，滚到底再按 offset 续。以前固定拉 2000，曲库超过
     2000 首时列表和「播放全部」会静默少一截，而「共 N 首」还显示全量。 */
  const PAGE_SIZE = 1000;
  let tracksSeq = 0;         // 请求序号：慢请求回来时若已有新搜索，丢弃它，别把旧页拼进新结果
  async function loadTracks(q, offset) {
    const at = offset || 0;
    const seq = ++tracksSeq;
    try {
      const params = { limit: PAGE_SIZE, offset: at };
      if (q) params.q = q;
      const data = await api('music_tracks', params);
      if (seq !== tracksSeq) return;
      const page = data.tracks || [];
      state.tracks = at > 0 ? state.tracks.concat(page) : page;
      state.total = Number(data.total) || state.tracks.length;
      renderTracks();
      $('libCount').textContent = '共 ' + data.total + ' 首';
      $('stamp').textContent = data.total + ' 首曲目';
    } catch (e) { /* toast 已在 api 里 */ }
  }
  function refreshRowState(row, t) {
    const snap = state.player;
    const current = sameTrack(snap.track, t);
    row.classList.toggle('is-current', current);
    row.classList.toggle('is-playing', !!(current && snap.playing));
    const btn = row.querySelector('.row-play');
    if (btn) {
      const label = current ? (snap.playing ? '暂停' : '播放') : '播放';
      btn.setAttribute('aria-label', label + '：' + (t.title || t.rel || ''));
      btn.title = label;
    }
  }
  function makeTrackRow(t, i, tracks, source, plId, isFav, inPlaylist) {
    const row = el('div', 'row track-row');
    row.dataset.trackId = String(t.id);
    row._track = t;
    const play = el('button', 'row-play');
    play.type = 'button';
    play.appendChild(el('span', 'row-no', String(i + 1)));
    play.appendChild(el('span', 'row-play-icon', '▶'));
    const wave = el('span', 'row-state');
    wave.setAttribute('aria-hidden', 'true');
    wave.appendChild(el('i'));
    wave.appendChild(el('i'));
    wave.appendChild(el('i'));
    play.appendChild(wave);
    row.appendChild(play);
    const main = el('div', 'main');
    main.appendChild(el('div', 't', t.title || t.rel));
    const subtitle = inPlaylist ? (t.artist || '')
      : ([t.artist, t.album].filter(Boolean).join(' · ') || t.rel);
    main.appendChild(el('div', 's', subtitle));
    row.appendChild(main);
    if (!inPlaylist) row.appendChild(el('span', 'dur', fmtDur(t.duration)));
    if (t.playable === false) {
      row.classList.add('is-unplayable');
      row.appendChild(el('span', 'bad-fmt', '不支持'));
    }
    /* 歌单内手动排序：后端早就有 playlist_reorder，界面一直没入口，
       用户只能删了再加。两个小按钮只在歌单详情里出现，曲库列表保持干净。 */
    if (inPlaylist && plId && plId !== 'favorites') {
      const tools = el('span', 'row-order');
      [['↑', -1], ['↓', 1]].forEach(([label, delta]) => {
        const btn = el('button', 'ghost row-move', label);
        btn.type = 'button';
        btn.title = delta < 0 ? '上移' : '下移';
        btn.setAttribute('aria-label', (delta < 0 ? '上移：' : '下移：') + (t.title || t.rel || ''));
        btn.disabled = (delta < 0 && i === 0) || (delta > 0 && i === tracks.length - 1);
        btn.onclick = (ev) => { ev.stopPropagation(); moveInPlaylist(tracks, i, delta, plId); };
        tools.appendChild(btn);
      });
      row.appendChild(tools);
    }
    const activate = () => {
      if (t.playable === false) {
        const ext = String(t.rel || '').split('.').pop().toUpperCase();
        toast('浏览器解不了 ' + ext + '，转成 mp3 再加进曲库就能播了');
        return;
      }
      activateTrack(t, tracks, i, source);
    };
    play.onclick = (e) => { e.stopPropagation(); activate(); };
    row.onclick = activate;
    row.tabIndex = 0;
    row.onkeydown = (e) => {
      if (e.target !== row) return;
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); activate(); }
    };
    row.oncontextmenu = (e) => {
      e.preventDefault();
      e.stopPropagation();
      openMenu(e.clientX, e.clientY, songMenu(t, plId, isFav));
    };
    refreshRowState(row, t);
    return row;
  }
  function renderTracks() {
    const box = $('trackList');
    const scrollTop = box.scrollTop;
    box.textContent = '';
    if (!state.tracks.length) {
      box.appendChild(el('div', 'empty', '曲库为空：先到「目录」添加本地音乐目录，再点「重新扫描」'));
    } else {
      const source = { id: '', name: $('search').value.trim() ? '搜索结果' : '整个曲库' };
      state.tracks.forEach((t, i) => box.appendChild(makeTrackRow(t, i, state.tracks, source)));
      if (state.total > state.tracks.length) {
        /* 以前这里静默截断：列表只有前 2000 首，「共 N 首」却写全量。
           现在把差额摊开说清楚，并给一个继续载入的入口。 */
        const more = el('button', 'ghost load-more',
          '加载更多（已载入 ' + state.tracks.length + ' / 共 ' + state.total + ' 首）');
        more.type = 'button';
        more.onclick = () => {
          more.disabled = true;
          more.textContent = '载入中…';
          loadTracks($('search').value.trim(), state.tracks.length);
        };
        box.appendChild(more);
      }
    }
    box.scrollTop = scrollTop;
    syncLibraryPlayButtons();
  }
  function syncLibraryPlayButtons() {
    const disabled = !state.tracks.length;
    $('libPlayAll').disabled = disabled;
    $('libShuffle').disabled = disabled;
  }

  // ---- 在线：搜索 → 试听（临时队列）/ 入库（下载进第一个音乐目录） ----
  /* 搜索记录：最近 8 个词，一行胶囊刚好排得开；点一下填回搜索框重搜。
     存在后端（data/music.json 的 history）而不是 localStorage——端口每次启动都不同，
     localStorage 按 origin 隔离，存本地等于每次重启都清空。 */
  const HIST_KEY = 'dg-online-hist';   // 老版本的本地存档，搬上来之后删掉
  const HIST_MAX = 8;
  let histEditing = false;   // 管理态：标签上多一个 ×，点一下就删
  let histCache = [];
  function readHist() { return histCache; }
  function readLegacyHist() {
    try {
      const list = JSON.parse(localStorage.getItem(HIST_KEY) || '[]');
      /* 读的时候也截断：写入虽已限长，但旧的 / 被手改过的存档不该一屏铺开 */
      return Array.isArray(list)
        ? list.filter((w) => typeof w === 'string' && w).slice(0, HIST_MAX)
        : [];
    } catch (e) { return []; }
  }
  function saveHist() {
    /* 先改本地再落盘：记录是可丢的，写盘失败不该卡住搜索 */
    api('music_history_save', { history: histCache }).catch(() => {});
  }
  async function loadHistory() {
    try {
      const data = await api('music_history', {});
      histCache = Array.isArray(data.history) ? data.history : [];
    } catch (e) { histCache = []; }
    const legacy = readLegacyHist();
    if (!histCache.length && legacy.length) {
      histCache = legacy;   // 老版本存的本地记录搬一次，别让升级把人丢掉
      saveHist();
    }
    if (localStorage.getItem(HIST_KEY) !== null) localStorage.removeItem(HIST_KEY);
    renderOnline();
  }
  function renderHist(box, list) {
    const wrap = el('div', 'hist-wrap');
    list.forEach((word) => {
      const tag = el('button', 'hist-tag' + (histEditing ? ' editing' : ''), word);
      tag.type = 'button';
      if (histEditing) {
        tag.title = '删除这条记录';
        tag.appendChild(el('span', 'hist-del', '×'));
        tag.onclick = (e) => { e.stopPropagation(); dropHist(word); };
      } else {
        tag.title = '再搜一次：' + word;
        tag.onclick = () => { $('onlineSearch').value = word; searchOnline(); };
      }
      wrap.appendChild(tag);
    });
    const manage = el('button', 'hist-manage', histEditing ? '完成' : '管理');
    manage.type = 'button';
    manage.title = histEditing ? '退出管理' : '管理搜索记录';
    manage.onclick = () => { histEditing = !histEditing; renderOnline(); };
    wrap.appendChild(manage);
    box.appendChild(wrap);
  }
  function dropHist(word) {
    histCache = readHist().filter((w) => w !== word);
    saveHist();
    renderOnline();
  }
  function pushHist(word) {
    histCache = [word].concat(readHist().filter((w) => w !== word)).slice(0, HIST_MAX);
    saveHist();
  }
  async function searchOnline() {
    const q = $('onlineSearch').value.trim();
    if (!q) { toast(state.onlineMode === 'playlist' ? '输入歌单关键词再搜' : '输入歌名或歌手再搜'); return; }
    const btn = $('onlineGo');
    btn.disabled = true;
    $('onlineCount').textContent = '搜索中…';
    try {
      if (state.onlineMode === 'playlist') {
        onlineOpenSeq++;
        const data = await api('music_online_playlist_search', { q: q, limit: 12 });
        state.onlinePlaylists = data.playlists || [];
        state.onlineProvider = data.provider_name || '';
        state.onlinePlaylist = null;
        state.online = [];
        pushHist(q);
        renderOnline();
        return;
      }
      const data = await api('music_online_search', { q: q });
      state.online = data.tracks || [];
      state.onlineProvider = data.provider_name || '';
      state.onlinePlaylist = null;
      state.badOnline.clear();   // 新的一页结果，之前的失败记录不再适用
      pushHist(q);               // 先记再画：空结果时这一笔也要出现在空框里
      renderOnline();
    } catch (e) {
      $('onlineCount').textContent = '';
    } finally {
      btn.disabled = false;
    }
  }
  /* 空框里：有搜索记录就只摆记录标签（可以管理、删除），一条都没有才退回那句提示。 */
  function emptyOnline(box, hint) {
    const hist = readHist();
    if (hist.length) renderHist(box, hist);
    else box.appendChild(el('div', 'empty', hint));
  }
  function renderOnline() {
    const box = $('onlineList');
    if (!box) return;
    if (state.onlineMode === 'playlist' && state.onlinePlaylist) {
      renderOnlinePlaylist(box);
      return;
    }
    /* 计数和列表同一个出口：行渲染出来，文案一定同步，
       不会出现「列表有 20 行、统计还停在搜索中」的半截状态。 */
    const bad = state.badOnline.size;
    box.textContent = '';
    if (state.onlineMode === 'playlist') {
      $('onlineCount').textContent = state.onlinePlaylists.length
        ? '共 ' + state.onlinePlaylists.length + ' 个歌单 · ' + (state.onlineProvider || '在线')
        : '';
      if (!state.onlinePlaylists.length) {
        emptyOnline(box, '输入关键词，点「搜索」找在线歌单');
        return;
      }
      const grid = el('div', 'pl-cards');
      state.onlinePlaylists.forEach((p) => grid.appendChild(makePlaylistCard(p)));
      box.appendChild(grid);
      box.scrollTop = 0;
      return;
    }
    $('onlineCount').textContent = state.online.length
      ? '共 ' + state.online.length + ' 首 · ' + (state.onlineProvider || '在线')
        + (bad ? '（' + bad + ' 首拿不到音频）' : '')
      : '';
    if (!state.online.length) {
      emptyOnline(box, '输入歌名或歌手，点「搜索」找在线歌');
      return;
    }
    state.online.forEach((t) => box.appendChild(makeOnlineRow(t)));
    box.scrollTop = 0;
  }

  // ---- 在线歌单：搜歌单 → 点开看整单 → 整单试听（仍是临时队列） ----
  function setOnlineMode(mode) {
    if (mode !== 'song' && mode !== 'playlist') return;
    onlineOpenSeq++;
    state.onlineMode = mode;
    state.online = [];
    state.onlinePlaylists = [];
    state.onlinePlaylist = null;
    state.badOnline.clear();
    const group = $('onlineMode');
    if (group) {
      group.querySelectorAll('.om-btn').forEach((b) => {
        const on = b.dataset.mode === mode;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }
    $('onlineSearch').placeholder = mode === 'playlist'
      ? '搜索在线歌单：名称 / 关键词' : '搜索在线歌曲：歌名 / 歌手';
    renderOnline();
  }
  function pinnedByPid(pid) {
    const key = String(pid || '');
    return state.pinnedOnline.find((p) => String(p.playlist_id) === key) || null;
  }
  async function loadPinnedOnline() {
    try { state.pinnedOnline = (await api('music_playlists', {}, true)).online_playlists || []; }
    catch (e) { /* 读不到就按当前为空的星标画 */ }
    renderOnline();
  }
  function pinStar(pid) {
    const pin = pinnedByPid(pid);
    const btn = el('button', 'pl-star' + (pin ? ' on' : ''), pin ? '★' : '☆');
    btn.type = 'button';
    btn.title = pin ? '取消固定在线歌单' : '固定到歌单列表（保存本地快照）';
    btn.setAttribute('aria-label', btn.title);
    btn.setAttribute('aria-pressed', pin ? 'true' : 'false');
    btn.dataset.pid = String(pid);
    btn.onclick = (e) => { e.stopPropagation(); togglePin(pid, btn); };
    return btn;
  }
  async function togglePin(pid, btn) {
    if (btn && btn.disabled) return;
    const pin = pinnedByPid(pid);
    const stars = Array.from(document.querySelectorAll('#onlineList .pl-star[data-pid="' + pid + '"]'));
    if (btn && stars.indexOf(btn) < 0) stars.push(btn);
    /* 先改星标再等接口：固定要拉整张歌单快照并落盘，慢的时候要等几秒，
       先把 ★/☆ 跟手翻过去、按钮禁用防连点；失败再翻回并恢复可点。 */
    const paintStar = (on) => {
      stars.forEach((b) => {
        b.classList.toggle('on', on);
        b.textContent = on ? '★' : '☆';
        const title = on ? '取消固定在线歌单' : '固定到歌单列表（保存本地快照）';
        b.title = title;
        b.setAttribute('aria-label', title);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    };
    const setBusy = (busy) => { stars.forEach((b) => { b.disabled = busy; }); };
    setBusy(true);
    paintStar(!pin);
    try {
      if (pin) {
        const data = await api('music_online_playlist_unpin', { id: pin.id });
        state.pinnedOnline = data.online_playlists || state.pinnedOnline;
        toast('已取消固定「' + pin.name + '」');
      } else {
        const data = await api('music_online_playlist_pin', { playlist_id: pid });
        state.pinnedOnline = data.online_playlists || state.pinnedOnline;
        toast((data.added ? '已固定「' : '已固定过「') + (data.playlist.name || '在线歌单') + '」，可在歌单页管理');
      }
      renderOnline();
      if (!pin) {
        document.querySelectorAll('#onlineList .pl-star[data-pid="' + pid + '"]')
          .forEach((b) => b.classList.add('pop'));
      }
      if ($('pane-pl') && $('pane-pl').classList.contains('on')) loadPlaylists();
    } catch (e) {
      paintStar(!!pin);
      setBusy(false);
    }
  }
  function makePlaylistCard(p) {
    const card = el('div', 'pl-card');
    card.dataset.playlistId = p.playlist_id;
    const cover = el('div', 'pl-card-cover', '♪');
    card.appendChild(cover);
    if (p.cover) {
      /* 封面是外链：图到了再换掉占位块，图挂了就保持 ♪，不留一个破图标。 */
      const img = new Image();
      img.className = 'pl-card-cover';
      img.alt = '';
      img.loading = 'lazy';
      img.onload = () => { if (cover.parentNode === card) card.replaceChild(img, cover); };
      img.src = p.cover;
      if (img.complete && img.naturalWidth) card.replaceChild(img, cover);
    }
    const main = el('div', 'pl-card-main');
    main.appendChild(el('div', 'pl-card-name', p.name || '未命名歌单'));
    const meta = [p.track_count ? p.track_count + ' 首' : '', p.creator].filter(Boolean).join(' · ');
    main.appendChild(el('div', 'pl-card-meta', meta || '在线歌单'));
    card.appendChild(main);
    card.appendChild(pinStar(p.playlist_id));
    card.onclick = () => openOnlinePlaylist(p);
    return card;
  }
  async function revalidateOnlineDetail(p, seq) {
    /* SWR：旧缓存先展示，后台校验成功后只更新页面与缓存；失败保留旧快照不打扰。
       保留当前滚动位置，别让人看到一半被异步刷新拽回顶部。 */
    api('music_online_playlist_detail', { playlist_id: p.playlist_id, refresh: true }, true).then((fresh) => {
      if (seq !== onlineOpenSeq) return;
      const cur = state.onlinePlaylist;
      if (!cur || String(cur.playlist_id) !== String(p.playlist_id)) return;
      if (!fresh || fresh.stale || !Array.isArray(fresh.tracks) || !fresh.tracks.length) {
        state.onlineStale = false; renderOnline(); return;
      }
      const keepTop = $('onlineList') ? $('onlineList').scrollTop : 0;
      state.onlinePlaylist = fresh.playlist || cur;
      state.online = fresh.tracks;
      state.onlineProvider = fresh.provider_name || state.onlineProvider;
      state.onlineCached = false;
      state.onlineStale = false;
      state.badOnline.clear();
      const prefs = window.Garden && window.Garden.musicPrefs;
      if (prefs && prefs.saveOnlineCache) {
        prefs.saveOnlineCache('online:' + p.playlist_id,
          (fresh.playlist && fresh.playlist.name) || p.name, fresh.tracks);
      }
      renderOnline();
      if ($('onlineList')) $('onlineList').scrollTop = keepTop;
    }).catch(() => {
      if (seq !== onlineOpenSeq) return;
      state.onlineStale = false;
      renderOnline();
    });
  }
  async function openOnlinePlaylist(p) {
    const seq = ++onlineOpenSeq;
    $('onlineCount').textContent = '读取歌单…';
    const pin = pinnedByPid(p.playlist_id);
    try {
      let data;
      if (pin) {
        /* 已固定的歌单先读本地快照秒开；打开后再后台静默刷新上游，
           刷新回来时若还停在同一个歌单才替换曲目，失败就继续用旧快照。 */
        data = await api('music_playlist_detail', { id: pin.id });
        if (seq !== onlineOpenSeq) return;
        state.onlinePlaylist = data.playlist || p;
        state.online = data.tracks || [];
        state.onlineProvider = data.provider_name || state.onlineProvider || '网易云';
        state.onlineCached = true;
        state.onlineStale = false;
        state.badOnline.clear();
        renderOnline();
        api('music_online_playlist_refresh', { id: pin.id }, true).then((res) => {
          if (seq !== onlineOpenSeq || !pinnedByPid(p.playlist_id)) return;
          const cur = state.onlinePlaylist;
          if (!cur || String(cur.playlist_id) !== String(p.playlist_id)) return;
          state.onlinePlaylist = res.playlist || cur;
          state.online = res.tracks || state.online;
          state.onlineProvider = res.provider_name || state.onlineProvider;
          state.onlineCached = false;
          state.onlineStale = false;
          state.badOnline.clear();
          renderOnline();
        }).catch(() => {});
        return;
      }
      data = await api('music_online_playlist_detail', { playlist_id: p.playlist_id });
      if (seq !== onlineOpenSeq) return;
      state.onlinePlaylist = data.playlist || p;
      state.online = data.tracks || [];
      state.onlineProvider = data.provider_name || state.onlineProvider || '网易云';
      state.onlineCached = !!data.cached;
      state.onlineStale = !!data.stale;
      state.badOnline.clear();
      /* 顺手写一份浏览器本地快照，主应用歌单面板切回这张临时在线歌单可秒开。 */
      const prefs = window.Garden && window.Garden.musicPrefs;
      if (prefs && prefs.saveOnlineCache) {
        prefs.saveOnlineCache('online:' + p.playlist_id,
          (data.playlist && data.playlist.name) || p.name, data.tracks || []);
      }
    } catch (e) {
      if (seq !== onlineOpenSeq) return;
      state.onlinePlaylist = null;   // 读失败就留在结果页，别进一个空壳
    }
    renderOnline();
    if (state.onlinePlaylist && !pin && state.onlineStale) revalidateOnlineDetail(p, seq);
  }
  function renderOnlinePlaylist(box) {
    const pl = state.onlinePlaylist;
    box.textContent = '';
    const head = el('div', 'opl-head');
    const back = el('button', 'ghost mini opl-back', '← 歌单');
    back.type = 'button';
    back.title = '返回歌单结果';
    back.onclick = () => {
      onlineOpenSeq++;
      state.onlinePlaylist = null;
      state.online = [];
      state.badOnline.clear();
      renderOnline();
    };
    head.appendChild(back);
    head.appendChild(el('div', 'opl-name', pl.name || '在线歌单'));
    head.appendChild(el('span', 'opl-count', state.online.length + ' 首'));
    if (state.onlineCached) {
      head.appendChild(el('span', 'opl-cache', state.onlineStale ? '本地快照 · 更新中' : '本地快照'));
    }
    if (pl.playlist_id) head.appendChild(pinStar(pl.playlist_id));
    const all = el('button', 'solid opl-more', '播放全部');
    all.type = 'button';
    all.disabled = !state.online.length;
    all.onclick = () => { if (state.online.length) previewOnline(state.online[0]); };
    head.appendChild(all);
    box.appendChild(head);
    const bad = state.badOnline.size;
    $('onlineCount').textContent = '共 ' + state.online.length + ' 首 · '
      + (state.onlineProvider || '在线') + (bad ? '（' + bad + ' 首拿不到音频）' : '');
    if (!state.online.length) {
      box.appendChild(el('div', 'empty', '这个歌单没有可试听的曲目'));
      return;
    }
    state.online.forEach((t) => box.appendChild(makeOnlineRow(t)));
    box.scrollTop = 0;
  }
  function makeOnlineRow(t) {
    const row = el('div', 'row online-row');
    row.dataset.onlineId = t.online_id;
    if (state.badOnline.has(t.online_id)) row.classList.add('online-bad');
    const play = el('button', 'row-play');
    play.type = 'button';
    play.title = '试听（不入库）';
    play.setAttribute('aria-label', '试听：' + (t.title || ''));
    play.appendChild(el('span', 'row-no', '▶'));
    play.onclick = (e) => { e.stopPropagation(); previewOnline(t); };
    row.appendChild(play);
    const main = el('div', 'main');
    main.appendChild(el('div', 't', t.title || '（无标题）'));
    main.appendChild(el('div', 's',
      [t.artist, t.album].filter(Boolean).join(' · ') || '未知歌手'));
    row.appendChild(main);
    if (t.fee === 1) {
      const tag = el('span', 'online-tag', '原版');
      tag.title = '版权受限的原版多半拿不到音频，试听失败就换翻唱版';
      row.appendChild(tag);
    }
    row.appendChild(el('span', 'dur', fmtDur(t.duration)));
    const done = state.imported.has(t.online_id);
    const imp = el('button', 'ghost mini', done ? '已入库' : '入库');
    imp.type = 'button';
    imp.disabled = done;
    imp.onclick = (e) => { e.stopPropagation(); if (!done) importOnline(t, imp); };
    row.appendChild(imp);
    row.onclick = () => previewOnline(t);
    return row;
  }
  function mapOnlineList(rows) {
    return (rows || []).map((x) => ({
      id: x.online_id || x.id, title: x.title, artist: x.artist, album: x.album,
      duration: x.duration, online: true
    }));
  }
  function previewOnline(t) {
    /* 整页结果入队、从点的那首开始：播不了的自动跳下一首，
       而不是让人对着停住的那首反复点。在线 id 是临时的，
       所以歌单正文里看不到它们（收藏歌单支持在线收藏）——要长期留在曲库就走「入库」。
       已用 ☆ 固定的在线歌单算「默认来源」（不带 temp，重启后按本地快照恢复）；
       没固定的在线歌单 / 在线搜索仍是临时队列，不顶替用户选的默认来源。 */
    const list = mapOnlineList(state.online);
    const at = list.findIndex((x) => x.id === t.online_id);
    const pl = state.onlinePlaylist;
    const pin = pl ? pinnedByPid(pl.playlist_id) : null;
    let source;
    if (pl) {
      source = pin
        ? { id: pin.id, name: pin.name || pl.name || '在线歌单' }
        : { id: 'online:' + (pl.playlist_id || ''), name: pl.name || '在线歌单', temp: true };
    } else source = { id: 'online', name: '在线搜索', temp: true };
    /* 搜索结果没法按 id 重放：把这队结果记一份，音乐卡歌单面板切回「在线搜索」标签 / 重启续播时靠它。 */
    const prefs = window.Garden && window.Garden.musicPrefs;
    if (!pl && prefs && prefs.rememberSearch) prefs.rememberSearch(list);
    playTracks(list, at < 0 ? 0 : at, source);
  }
  async function importOnline(t, btn) {
    btn.disabled = true;
    btn.textContent = '下载中';
    try {
      const data = await api('music_online_import', {
        online_id: t.online_id, title: t.title, artist: t.artist
      });
      const name = (data.track && data.track.title) || t.title;
      if (data.duplicate) toast('目标文件夹已有这首，无需重复下载：' + name);
      else toast('已入库：' + name);
      state.imported.add(t.online_id);
      btn.textContent = '已入库';
      loadTracks($('search').value);
    } catch (e) {
      btn.disabled = false;
      btn.textContent = '入库';
    }
  }

  // ---- 音乐设置：下载位置 / 每页条数 / 入库命名 ----
  function showDest() {
    /* 「入库会下载到哪」直接写在提示里：设了位置看路径，没设说清楚是跟随曲库。 */
    const dir = state.settings.download_dir;
    $('onlineDest').textContent = dir || '第一个音乐目录';
    $('onlineDest').title = dir || '';
  }
  async function loadSettings() {
    try {
      const data = await api('music_settings', {});
      state.settings = data.settings || state.settings;
    } catch (e) { /* 设置读不到不该连曲库一起打不开 */ }
    showDest();
  }
  function fillSettingsForm() {
    $('msetDir').value = state.settings.download_dir || '';
    $('msetDir').title = state.settings.download_dir || '';
    $('msetLimit').value = String(state.settings.search_limit || 20);
    $('msetFormat').value = state.settings.name_format || 'artist-title';
  }
  function setSettingsOpen(open) {
    $('mset').hidden = !open;
    $('msetMask').hidden = !open;
    if (open) fillSettingsForm();
  }
  async function pickDownloadDir() {
    const btn = $('msetPick');
    btn.disabled = true;
    btn.textContent = '选择中';
    try {
      /* 起点由服务端定：当前设置 > 第一个曲库目录，所以对话框从音乐库那边打开。 */
      const data = await api('music_pick_dir', { initial: $('msetDir').value.trim() });
      if (!data.cancel && data.path) {
        $('msetDir').value = data.path;
        $('msetDir').title = data.path;
      }
    } catch (e) { /* toast 已在 api 里 */ } finally {
      btn.disabled = false;
      btn.textContent = '浏览…';
    }
  }
  async function saveSettings() {
    const patch = {
      download_dir: $('msetDir').value.trim(),
      search_limit: Number($('msetLimit').value) || 20,
      name_format: $('msetFormat').value
    };
    try {
      const data = await api('music_settings_save', patch);
      state.settings = data.settings || state.settings;
      showDest();
      setSettingsOpen(false);
      /* 下载位置不在曲库目录里时后端会顺手加进音乐目录，如实说出来。 */
      toast(data.added_dir ? '设置已保存，并把下载位置加入了音乐目录' : '设置已保存');
    } catch (e) { /* 保存失败保持面板开着，让人改完再试 */ }
  }

  // ---- 目录 ----
  async function loadDirs() {
    try {
      const data = await api('music_dirs', {});
      state.dirs = data.dirs || [];
      const box = $('dirList');
      box.textContent = '';
      if (!state.dirs.length) {
        box.appendChild(el('div', 'empty', '还没有登记音乐目录'));
        return;
      }
      state.dirs.forEach((d) => {
        const row = el('div', 'dir-row');
        row.appendChild(el('span', 'p', d.path));
        row.appendChild(el('span', d.exists ? 'ok' : 'bad', d.exists ? '存在' : '已失效'));
        const del = el('button', 'del', '移除');
        del.className = 'ghost mini';
        del.onclick = async () => {
          await api('music_remove_dir', { path: d.path });
          toast('已移除目录');
          loadDirs();
          loadTracks($('search').value);
        };
        row.appendChild(del);
        box.appendChild(row);
      });
    } catch (e) { /* toast 已在 api 里 */ }
  }

  // ---- 歌单 ----
  async function loadPlaylists() {
    try {
      const data = await api('music_playlists', {});
      state.playlists = data.playlists || [];
      state.pinnedOnline = data.online_playlists || [];
      renderPlaylists();
      $('plCount').textContent = (state.playlists.length + state.pinnedOnline.length) + ' 个歌单';
      const known = state.playlists.some((p) => p.id === state.current)
        || state.pinnedOnline.some((p) => p.id === state.current);
      if (!state.current || !known) {
        state.current = state.playlists.length ? state.playlists[0].id
          : (state.pinnedOnline.length ? state.pinnedOnline[0].id : null);
      }
      if (state.current) await loadDetail(state.current);
      else { state.detail = null; $('plDetail').textContent = ''; }
      if (!$('plDetail').children.length) {
        $('plDetail').appendChild(el('div', 'empty', '从左侧选一个歌单'));
      }
    } catch (e) { /* toast 已在 api 里 */ }
  }
  function renderPlaylists() {
    const box = $('plList');
    box.textContent = '';
    if (!state.playlists.length && !state.pinnedOnline.length) {
      box.appendChild(el('div', 'empty', '还没有歌单'));
      return;
    }
    state.playlists.forEach((p) => {
      const item = el('div', 'pl-item' + (p.id === state.current ? ' on' : '')
        + (p.fav ? ' fav' : ''));
      if (p.fav) item.appendChild(el('span', 'star', '★'));
      item.appendChild(el('span', 'nm', p.name));
      item.appendChild(el('span', 'cnt', p.tracks.length + ' 首'));
      // 收藏是内置默认歌单：不给改名/删除入口
      if (!p.fav) {
        item.oncontextmenu = (e) => {
          e.preventDefault();
          e.stopPropagation();
          openMenu(e.clientX, e.clientY, playlistMenu(p));
        };
      }
      item.onclick = () => { state.current = p.id; loadPlaylists(); };
      box.appendChild(item);
    });
    /* 固定在线歌单排在本地歌单下面：同样支持右键「改名 / 移除歌单」，移除即取消固定。 */
    state.pinnedOnline.forEach((p) => {
      const item = el('div', 'pl-item online' + (p.id === state.current ? ' on' : ''));
      item.dataset.onlineId = p.playlist_id;
      item.appendChild(el('span', 'nm', p.name));
      item.appendChild(el('span', 'otag', '在线'));
      item.appendChild(el('span', 'cnt', (p.track_count || 0) + ' 首'));
      item.oncontextmenu = (e) => {
        e.preventDefault();
        e.stopPropagation();
        openMenu(e.clientX, e.clientY, playlistMenu(Object.assign({ online: true }, p)));
      };
      item.onclick = () => { state.current = p.id; loadPlaylists(); };
      box.appendChild(item);
    });
  }
  async function loadDetail(id) {
    const seq = ++detailSeq;
    if (String(id).indexOf('online:') === 0) return loadPinnedDetail(id, seq);
    const data = await api('music_playlist_detail', { id: id });
    if (seq !== detailSeq || state.current !== id) return;
    state.detail = data;
    const box = $('plDetail');
    box.textContent = '';
    const isFav = !!data.playlist.fav;
    const source = { id: id, name: data.playlist.name };
    const head = el('div', 'pl-head');
    if (isFav) {
      const name = el('div', 'pl-name');
      name.appendChild(el('span', 'star', '★'));
      name.appendChild(el('span', null, data.playlist.name));
      head.appendChild(name);
    } else {
      const nameInput = el('input');
      nameInput.type = 'text';
      nameInput.value = data.playlist.name;
      nameInput.onchange = async () => {
        await api('music_playlist_rename', { id: id, name: nameInput.value.trim() });
        toast('已改名');
        loadPlaylists();
      };
      head.appendChild(nameInput);
    }
    const playAll = el('button', 'solid', '播放全部');
    playAll.type = 'button';
    playAll.onclick = () => playTracks(data.tracks, 0, source);
    head.appendChild(playAll);
    const shuffle = el('button', 'ghost', '随机');
    shuffle.type = 'button';
    shuffle.onclick = () => shuffleTracks(data.tracks, source);
    head.appendChild(shuffle);
    const addFolder = el('button', 'ghost', '从文件夹导入');
    addFolder.onclick = () => showFolderPicker(id);
    head.appendChild(addFolder);
    const add = el('button', 'ghost', '加当前曲目');
    add.onclick = () => showAddPicker(id);
    head.appendChild(add);
    box.appendChild(head);
    const rows = el('div', 'pl-rows');
    box.appendChild(rows);
    renderDetailRows();
  }
  function renderDetailRows() {
    const data = state.detail;
    const rows = $('plDetail').querySelector('.pl-rows');
    if (!data || !rows) return;
    const scrollTop = rows.scrollTop;
    const pickers = Array.from(rows.children).filter((n) =>
      n.classList.contains('add-picker') || n.classList.contains('folder-picker'));
    rows.textContent = '';
    if (!data.tracks.length) {
      rows.appendChild(el('div', 'empty',
        data.playlist.fav ? '还没有收藏的歌：在曲库或歌单里右键「收藏歌曲」' : '歌单还是空的'));
    } else {
      const source = { id: data.playlist.id, name: data.playlist.name };
      data.tracks.forEach((t, i) => rows.appendChild(makeTrackRow(
        t, i, data.tracks, source, data.playlist.id, !!data.playlist.fav, true)));
    }
    pickers.forEach((n) => rows.appendChild(n));
    rows.scrollTop = scrollTop;
  }
  /* 固定在线歌单详情：头部改名/播放/随机/刷新，列表来自本地快照；播放按「默认来源」走。 */
  async function loadPinnedDetail(id, seq) {
    let data;
    try { data = await api('music_playlist_detail', { id: id }); }
    catch (e) { return; }
    if (seq !== detailSeq || state.current !== id) return;
    state.detail = data;
    const pl = data.playlist || {};
    const list = mapOnlineList(data.tracks);
    const source = { id: id, name: pl.name || '在线歌单' };   // 不带 temp：算默认来源
    const box = $('plDetail');
    box.textContent = '';
    const head = el('div', 'pl-head');
    head.appendChild(el('span', 'otag', '在线'));
    const nameInput = el('input');
    nameInput.type = 'text';
    nameInput.value = pl.name || '';
    nameInput.title = '改名（只改本地显示名，刷新快照不会覆盖）';
    nameInput.onchange = async () => {
      const v = nameInput.value.trim();
      if (!v) { nameInput.value = pl.name || ''; return; }
      try {
        const res = await api('music_online_playlist_rename', { id: id, name: v });
        state.pinnedOnline = res.online_playlists || state.pinnedOnline;
        toast('已改名');
        loadPlaylists();
      } catch (e) { nameInput.value = pl.name || ''; }
    };
    head.appendChild(nameInput);
    const playAll = el('button', 'solid', '播放全部');
    playAll.type = 'button';
    playAll.onclick = () => playTracks(list, 0, source);
    head.appendChild(playAll);
    const shuffle = el('button', 'ghost', '随机');
    shuffle.type = 'button';
    shuffle.onclick = () => shuffleTracks(list, source);
    head.appendChild(shuffle);
    const refresh = el('button', 'ghost', '刷新曲目');
    refresh.type = 'button';
    refresh.title = '从网易云重新拉取最新曲目写回快照';
    refresh.onclick = async () => {
      refresh.disabled = true;
      try {
        const res = await api('music_online_playlist_refresh', { id: id });
        state.pinnedOnline = res.online_playlists || state.pinnedOnline;
        toast('已刷新在线歌单');
        loadPlaylists();
      } catch (e) { refresh.disabled = false; }
    };
    head.appendChild(refresh);
    box.appendChild(head);
    const rows = el('div', 'pl-rows');
    box.appendChild(rows);
    if (!list.length) {
      rows.appendChild(el('div', 'empty', '在线歌单快照还是空的，点「刷新曲目」重试'));
      return;
    }
    data.tracks.forEach((t, i) => {
      const row = el('div', 'row online-row');
      row.dataset.onlineId = t.online_id || t.id;
      const play = el('button', 'row-play');
      play.type = 'button';
      play.title = '播放（在线流）';
      play.setAttribute('aria-label', '播放：' + (t.title || ''));
      play.appendChild(el('span', 'row-no', '▶'));
      play.onclick = (e) => { e.stopPropagation(); playTracks(list, i, source); };
      row.appendChild(play);
      const main = el('div', 'main');
      main.appendChild(el('div', 't', t.title || '（无标题）'));
      main.appendChild(el('div', 's', [t.artist, t.album].filter(Boolean).join(' · ') || '未知歌手'));
      row.appendChild(main);
      if (t.fee === 1) row.appendChild(el('span', 'online-tag', '原版'));
      row.appendChild(el('span', 'dur', fmtDur(t.duration)));
      row.onclick = () => playTracks(list, i, source);
      rows.appendChild(row);
    });
  }
  function showAddPicker(plId) {
    const picker = el('div', 'panel');
    picker.style.cssText = 'margin:12px 16px;padding:8px 0;max-height:260px;overflow:auto';
    const tracks = state.tracks.length ? state.tracks : [];
    if (!tracks.length) {
      picker.appendChild(el('div', 'empty', '曲库为空，先扫描目录'));
    }
    tracks.slice(0, 300).forEach((t) => {
      const row = el('div', 'row');
      const main = el('div', 'main');
      main.appendChild(el('div', 't', t.title || t.rel));
      main.appendChild(el('div', 's', t.artist || ''));
      row.appendChild(main);
      const add = el('button', 'ghost mini', '+');
      add.onclick = async () => {
        await api('music_playlist_add', { id: plId, track_id: t.id });
        toast('已加入歌单');
        loadDetail(plId);
        loadPlaylists();
      };
      row.appendChild(add);
      picker.appendChild(row);
    });
    const box = $('plDetail');
    const existed = box.querySelector('.add-picker');
    if (existed) existed.remove();
    const folderPicker = box.querySelector('.folder-picker');
    if (folderPicker) folderPicker.remove();
    picker.className = 'panel add-picker';
    (box.querySelector('.pl-rows') || box).appendChild(picker);
  }
  async function showFolderPicker(plId) {
    const box = $('plDetail');
    let picker = box.querySelector('.folder-picker');
    if (picker) { picker.remove(); return; }   // 再点一次收起
    const addPicker = box.querySelector('.add-picker');
    if (addPicker) addPicker.remove();
    let folders = [];
    try {
      folders = (await api('music_folders', {})).folders || [];
    } catch (e) { return; }
    picker = el('div', 'panel folder-picker');
    picker.style.cssText = 'margin:12px 16px;padding:8px 0;max-height:300px;overflow:auto';
    if (!folders.length) {
      picker.appendChild(el('div', 'empty', '曲库为空，先到「目录」添加并扫描'));
    }
    folders.forEach((f) => {
      const row = el('div', 'row');
      const main = el('div', 'main');
      const label = (f.dir + (f.prefix ? '/' + f.prefix : '')).replace(/\\/g, '/');
      main.appendChild(el('div', 't', label));
      main.appendChild(el('div', 's', f.count + ' 首'));
      row.appendChild(main);
      const add = el('button', 'ghost mini', '导入');
      add.onclick = async () => {
        add.disabled = true;
        try {
          const data = await api('music_playlist_import_folder',
            { id: plId, dir: f.dir, prefix: f.prefix });
          toast('导入 ' + data.added + ' 首' + (data.added < data.matched ? '（跳过已存在）' : ''));
          loadDetail(plId);
          loadPlaylists();
        } catch (e) { add.disabled = false; }
      };
      row.appendChild(add);
      picker.appendChild(row);
    });
    (box.querySelector('.pl-rows') || box).appendChild(picker);
  }

  // ---- 共享播放器 UI ----
  const MODE_TEXT = { order: '顺序', shuffle: '随机', loop: '循环' };
  const MODE_TITLE = { order: '顺序播放', shuffle: '随机播放', loop: '循环播放' };
  let lastQueueKey = null;
  let queueOpen = false;

  function queueKey() {
    const player = musicPlayer();
    if (!player) return '';
    const source = player.source() || {};
    return JSON.stringify([
      source.id || '', source.name || '',
      player.list().map((t) => [t.id, t.title, t.artist])
    ]);
  }
  function updateProgress(snap) {
    const duration = Math.max(0, Number(snap.duration) || 0);
    const time = Math.max(0, Number(snap.time) || 0);
    const seek = $('mpSeek');
    seek.max = String(duration || 1);
    seek.value = String(duration ? Math.min(time, duration) : 0);
    seek.disabled = !duration;
    $('mpTime').textContent = fmtDur(time);
    $('mpDuration').textContent = fmtDur(duration);
  }
  /* 封面：先用首字母/♪ 兜底，图到了再换上；没有内嵌封面就维持首字母块。
   后端 /music/<id>/cover 找不到图会回 404，img 的 onerror 让这一格保持原样。 */
  let coverToken = 0;
  function paintCover(track) {
    const box = $('mpCover');
    if (!box) return;
    const title = track ? String(track.title || track.rel || '未知曲目') : '';
    box.textContent = track ? (Array.from(title)[0] || '♪') : '♪';
    box.classList.remove('has-art');
    if (!track || !track.id) return;
    const token = ++coverToken;
    const img = new Image();
    img.alt = '';
    img.onload = () => {
      if (token !== coverToken) return;         // 已经切到别的歌，别把旧封面贴上来
      box.textContent = '';
      box.appendChild(img);
      box.classList.add('has-art');
    };
    img.src = '/music/' + encodeURIComponent(String(track.id)) + '/cover?w=96';
  }

  function updateMiniPlayer(snap, trackChanged, playingChanged, force) {
    const hasTrack = !!snap.track;
    $('miniPlayer').hidden = !hasTrack;
    document.body.classList.toggle('player-active', hasTrack);
    if (trackChanged || force) {
      const title = hasTrack ? String(snap.track.title || snap.track.rel || '未知曲目') : '';
      $('mpTitle').textContent = title;
      $('mpTitle').title = title;
      $('mpArtist').textContent = hasTrack ? (snap.track.artist || '未知歌手') : '';
      paintCover(hasTrack ? snap.track : null);
      const source = musicPlayer() && musicPlayer().source();
      $('miniPlayer').title = source && source.name ? source.name : '';
    }
    if (playingChanged || force) {
      $('mpPlay').textContent = snap.playing ? '❚❚' : '▶';
      $('mpPlay').setAttribute('aria-label', snap.playing ? '暂停' : '播放');
      $('mpPlay').title = snap.playing ? '暂停' : '播放';
    }
    if (force || $('mpMode').dataset.mode !== snap.mode) {
      $('mpMode').dataset.mode = snap.mode;
      $('mpMode').textContent = MODE_TEXT[snap.mode] || '顺序';
      $('mpMode').title = MODE_TITLE[snap.mode] || '顺序播放';
    }
    if (force || Number($('mpVolume').value) !== Number(snap.volume)) {
      $('mpVolume').value = String(snap.volume);
    }
    $('mpQueueCount').textContent = String(snap.count || 0);
    updateProgress(snap);
  }
  function refreshTrackRows() {
    document.querySelectorAll('.track-row[data-track-id]').forEach((row) => {
      refreshRowState(row, row._track || state.player.track);
    });
  }
  function renderQueue() {
    const box = $('queueList');
    const player = musicPlayer();
    const list = player ? player.list() : [];
    const source = player ? player.source() : { name: '' };
    box.textContent = '';
    $('queueSource').textContent = (source.name || '当前队列') + ' · ' + list.length + ' 首';
    if (!list.length) {
      box.appendChild(el('div', 'empty', '队列为空'));
      return;
    }
    list.forEach((t, i) => {
      const current = sameTrack(state.player.track, t);
      const row = el('div', 'queue-row' + (current ? ' is-current' : ''));
      row.appendChild(el('span', 'queue-no', String(i + 1)));
      const main = el('div', 'queue-main');
      main.appendChild(el('div', 'queue-name', t.title || t.rel));
      main.appendChild(el('div', 'queue-artist', t.artist || ''));
      row.appendChild(main);
      const drop = el('button', 'ghost queue-drop', '移除');
      drop.type = 'button';
      drop.setAttribute('aria-label', '从队列移除：' + (t.title || t.rel || ''));
      drop.onclick = (e) => {
        e.stopPropagation();
        Promise.resolve(player.dropTrack(t.id)).catch(playerError);
      };
      row.appendChild(drop);
      row.onclick = () => activateTrack(t, list, i, source);
      box.appendChild(row);
    });
  }
  function setQueueOpen(open) {
    queueOpen = !!open;
    $('queueMask').hidden = !queueOpen;
    $('queueDrawer').hidden = !queueOpen;
    $('queueDrawer').setAttribute('aria-hidden', String(!queueOpen));
    $('mpQueue').setAttribute('aria-expanded', String(queueOpen));
    if (queueOpen) {
      renderQueue();
      $('queueClose').focus();
    } else {
      $('mpQueue').focus();
    }
  }
  function onPlayerSnapshot(snap) {
    const prev = state.player;
    const firstSnapshot = lastQueueKey === null;
    const key = queueKey();
    const queueChanged = key !== lastQueueKey;
    const trackChanged = !sameTrack(prev.track, snap.track)
      || (prev.track && snap.track && (prev.track.title !== snap.track.title || prev.track.artist !== snap.track.artist));
    const playingChanged = prev.playing !== snap.playing;
    const modeChanged = prev.mode !== snap.mode;
    const volumeChanged = prev.volume !== snap.volume;
    state.player = snap;
    lastQueueKey = key;
    if (!queueChanged && !trackChanged && !playingChanged && !modeChanged && !volumeChanged) {
      updateProgress(snap);
      return;
    }
    updateMiniPlayer(snap, trackChanged, playingChanged, firstSnapshot);
    if (queueChanged) {
      renderTracks();
      renderDetailRows();
      renderQueue();
    } else {
      if (trackChanged || playingChanged) refreshTrackRows();
      if (queueOpen && (trackChanged || playingChanged)) renderQueue();
    }
  }
  function bindPlayerUI() {
    const player = musicPlayer();
    $('mpPrev').onclick = () => Promise.resolve(player.prev()).catch(playerError);
    $('mpPlay').onclick = () => Promise.resolve(player.toggle()).catch(playerError);
    $('mpNext').onclick = () => Promise.resolve(player.next()).catch(playerError);
    $('mpSeek').oninput = (e) => {
      const value = Number(e.target.value);
      $('mpTime').textContent = fmtDur(value);
      Promise.resolve(player.seek(value)).catch(playerError);
    };
    $('mpVolume').oninput = (e) => Promise.resolve(player.setVolume(Number(e.target.value))).catch(playerError);
    $('mpMode').onclick = () => {
      const order = ['order', 'shuffle', 'loop'];
      const next = order[(order.indexOf(player.mode()) + 1) % order.length];
      Promise.resolve(player.setMode(next)).catch(playerError);
    };
    $('mpQueue').onclick = () => setQueueOpen(!queueOpen);
    $('queueClose').onclick = () => setQueueOpen(false);
    $('queueMask').onclick = () => setQueueOpen(false);
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && queueOpen) { e.preventDefault(); setQueueOpen(false); }
    });
  }
  function markBadOnline(id) {
    state.badOnline.add(id);
    const row = document.querySelector('#onlineList .online-row[data-online-id="' + id + '"]');
    if (row) row.classList.add('online-bad');
    if (!state.online.length) return;
    $('onlineCount').textContent = '共 ' + state.online.length + ' 首 · '
      + (state.onlineProvider || '在线') + '（' + state.badOnline.size + ' 首拿不到音频）';
  }
  function initPlayer() {
    const player = musicPlayer();
    if (!player) { toast('播放器未加载'); return; }
    window.addEventListener('garden:music-notice', (e) => {
      const d = e.detail || {};
      /* 引擎的提示一律走播放器上沿的小气泡（跟主题走）。带 id 的那类专指
         「这首拿不到音频、已经替你跳走了」，顺手把那一行标灰累加统计。 */
      if (d.id) markBadOnline(d.id);
      if (d.message) bubble(d.message);
    });
    try { player.init(); }
    catch (e) { playerError(e); return; }
    bindPlayerUI();
    player.subscribe(onPlayerSnapshot);
  }

  // ---- 事件 ----
  function bind() {
    $('libPlayAll').onclick = () => playTracks(state.tracks, 0, {
      id: '', name: $('search').value.trim() ? '搜索结果' : '整个曲库'
    });
    $('libShuffle').onclick = () => shuffleTracks(state.tracks, {
      id: '', name: $('search').value.trim() ? '搜索结果' : '整个曲库'
    });
    /* 扫描状态：轮询失败就安静退场，不走 api() 的 toast——进度条断了不值得弹窗。 */
  async function scanStatus() {
    try {
      const res = await fetch('/api/music_scan_status', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}'
      });
      const payload = await res.json();
      return payload && payload.ok ? (payload.data.status || null) : null;
    } catch (e) { return null; }
  }

  $('rescan').onclick = async () => {
      const btn = $('rescan');
      btn.disabled = true;
      btn.textContent = '扫描中…';
      /* 重扫是同步接口（一次请求等它扫完），但它已不占整库锁：
         这期间可以并发轮询进度，别的地方（笔记、播放）也不会被冻住。 */
      let stopped = false;
      const tick = async () => {
        if (stopped) return;
        const st = await scanStatus();
        if (stopped) return;
        if (st && st.running) {
          btn.textContent = st.total ? ('扫描中 ' + st.done + '/' + st.total) : '扫描中…';
          setTimeout(tick, 500);
        } else {
          setTimeout(tick, 800);
        }
      };
      setTimeout(tick, 300);
      try {
        const data = await api('music_rescan', {});
        /* 另一个窗口正在扫：这次没开工，别报「扫描完成：undefined 首」。 */
        if (data.started === false) {
          toast('已经有一次扫描在进行，稍等它跑完');
        } else {
          const extra = data.reused ? ('（复用 ' + data.reused + '，新增 ' + data.added + '）') : '';
          toast('扫描完成：' + data.tracks + ' 首' + extra + '，跳过 ' + data.skipped_dirs + ' 个目录');
        }
        loadTracks($('search').value);
        loadDirs();
        if (state.current) loadDetail(state.current);
      } finally {
        stopped = true;
        btn.disabled = false;
        btn.textContent = '重新扫描';
      }
    };
    let searchTimer = null;
    $('search').oninput = () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => loadTracks($('search').value.trim()), 200);
    };
    $('dirAdd').onclick = async () => {
      const path = $('dirInput').value.trim();
      if (!path) { toast('请填写目录路径'); return; }
      try {
        await api('music_add_dir', { path: path });
        $('dirInput').value = '';
        toast('目录已添加，点「重新扫描」建索引');
        loadDirs();
      } catch (e) { /* toast 已在 api 里 */ }
    };
    $('dirInput').onkeydown = (e) => { if (e.key === 'Enter') $('dirAdd').click(); };
    $('onlineGo').onclick = searchOnline;
    $('onlineMode').addEventListener('click', (e) => {
      const btn = e.target.closest('.om-btn');
      if (btn) setOnlineMode(btn.dataset.mode);
    });
    $('onlineSearch').onkeydown = (e) => {
      if (e.key === 'Enter') { e.preventDefault(); searchOnline(); }
    };
    /* 清空搜索框就退回空态：那一框里重新摆出搜索记录 */
    $('onlineSearch').addEventListener('input', () => {
      if ($('onlineSearch').value.trim()) return;
      if (state.onlineMode === 'playlist') {
        if (!state.onlinePlaylists.length && !state.onlinePlaylist) return;
        state.onlinePlaylists = [];
        state.onlinePlaylist = null;
        state.online = [];
        renderOnline();
        return;
      }
      if (!state.online.length) return;
      state.online = [];
      state.badOnline.clear();
      renderOnline();
    });
    $('onlineSet').onclick = () => setSettingsOpen(true);
    $('msetClose').onclick = () => setSettingsOpen(false);
    $('msetCancel').onclick = () => setSettingsOpen(false);
    $('msetMask').onclick = () => setSettingsOpen(false);
    $('msetPick').onclick = pickDownloadDir;
    $('msetClear').onclick = () => { $('msetDir').value = ''; $('msetDir').title = ''; };
    $('msetSave').onclick = saveSettings;
    $('mset').onkeydown = (e) => { if (e.key === 'Escape') setSettingsOpen(false); };
    $('plNew').onclick = async () => {
      const name = await askText('新建歌单', '');
      if (!name) return;
      try {
        const data = await api('music_playlist_create', { name: name });
        state.current = data.playlist.id;
        toast('歌单已创建');
        loadPlaylists();
      } catch (e) { /* toast 已在 api 里 */ }
    };
    // 空白处右键：左侧=新建/导入，右侧歌曲区=导入/加曲目（行内的右键由行自己接管）
    $('plList').oncontextmenu = (e) => {
      if (e.target.closest('.pl-item')) return;
      e.preventDefault();
      openMenu(e.clientX, e.clientY, [
        { label: '+ 新建歌单', act: () => $('plNew').click() },
        { label: '从文件夹导入…', act: () => {
          if (!state.current) { toast('先选一个歌单'); return; }
          showFolderPicker(state.current);
        } }
      ]);
    };
    $('plDetail').oncontextmenu = (e) => {
      if (e.target.closest('.row')) return;
      e.preventDefault();
      if (!state.current) {
        openMenu(e.clientX, e.clientY, [
          { label: '+ 新建歌单', act: () => $('plNew').click() }
        ]);
        return;
      }
      openMenu(e.clientX, e.clientY, [
        { label: '从文件夹导入…', act: () => showFolderPicker(state.current) },
        { label: '加当前曲目…', act: () => showAddPicker(state.current) }
      ]);
    };
    window.addEventListener('storage', (e) => {
      if (e.key === 'dg-theme' || e.key === 'dg-accent') {
        document.documentElement.dataset.theme = localStorage.getItem('dg-theme') || 'light';
        document.documentElement.dataset.accent = localStorage.getItem('dg-accent') || 'purple';
      }
    });
    // 音乐卡那边收藏变化：刷新曲库收藏标记与收藏歌单内容
    window.addEventListener('storage', (e) => {
      if (e.key !== FAV_SYNC_KEY) return;
      loadTracks($('search').value);
      if (state.current || state.playlists.length) loadPlaylists();
    });
  }

  // ---- 启动 ----
  initTabs();
  bind();
  initPlayer();
  renderOnline();
  loadPinnedOnline();
  loadSettings();
  loadHistory();
  loadTracks('');
})();
