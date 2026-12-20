/* 歌单面板曲目搜索匹配口径（12-16）：与音乐曲库 / 软件搜索同一套归一化、多词 AND 与按序近似，
   并确认过滤后仍带回原队列下标。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-switch-search.js'), 'utf8');

function load() {
  const window = {};
  vm.runInNewContext(SRC, { window, console, String, Array, RegExp });
  return window.Garden.musicTrackFilter;
}

const tracks = [
  { title: '海的形', artist: '昙轩', album: '海の形' },
  { title: '日落', artist: '陈奕迅', album: '日出日落' },
  { title: '海边的卡夫卡', artist: '未知', album: '' }
];

test('归一化：NFKC / 去零宽 / 压空白 / 小写', () => {
  const f = load();
  assert.equal(f.norm('  Ａ\u200bＢ\t  C  '), 'ab c');
  assert.equal(f.norm(null), '');
  assert.equal(f.norm(undefined), '');
  assert.equal(f.norm(''), '');
});

test('空查询返回全部并保留原下标', () => {
  const f = load();
  for (const q of ['', '   ', null, undefined]) {
    const r = f.filterTracks(tracks, q);
    assert.equal(r.matched, 3);
    assert.equal(r.total, 3);
    assert.deepEqual(r.items.map((x) => x.index), [0, 1, 2]);
  }
});

test('歌名 / 歌手 / 专辑任一命中 + 多词 AND 跨字段命中', () => {
  const f = load();
  assert.deepEqual(f.filterTracks(tracks, '日落').items.map((x) => x.index), [1]);
  assert.deepEqual(f.filterTracks(tracks, '陈奕迅').items.map((x) => x.index), [1]);
  assert.deepEqual(f.filterTracks(tracks, '日出').items.map((x) => x.index), [1]);
  assert.deepEqual(f.filterTracks(tracks, '陈奕迅 日落').items.map((x) => x.index), [1]);
  assert.deepEqual(f.filterTracks(tracks, '陈奕迅 不存在').items, []);
  // 全角 / 大小写 / 零宽不影响命中
  assert.deepEqual(f.filterTracks([{ title: 'ABC', artist: 'X' }], 'ａ\u200bｂｃ').items.map((x) => x.index), [0]);
});

test('过滤后 index 仍是原列表下标，不因过滤重排', () => {
  const f = load();
  const r = f.filterTracks(tracks, '海');
  assert.deepEqual(r.items.map((x) => x.index), [0, 2]);
  assert.equal(r.items[1].track.title, '海边的卡夫卡');
});

test('严格命中为零时走按序近似：3 字以上且覆盖 ≥ .75', () => {
  const f = load();
  assert.deepEqual(f.filterTracks(tracks, '海边卡夫卡').items.map((x) => x.index), [2]);
  // 两字不做近似，避免短词误报
  assert.deepEqual(f.filterTracks([{ title: '海边的卡夫卡' }], '海卡').items, []);
  // 乱序不算近似
  assert.deepEqual(f.filterTracks([{ title: '海边的卡夫卡' }], '卡海边').items, []);
});

test('坏输入安全：null / 非数组 / 缺字段', () => {
  const f = load();
  assert.equal(f.filterTracks(null, 'x').items.length, 0);
  assert.deepEqual(f.filterTracks(undefined, '').matched, 0);
  assert.equal(f.filterTracks([null, {}, { title: '歌' }], '歌').matched, 1);
  assert.equal(f.filterTracks([null, {}, { title: '歌' }], '歌').items[0].index, 2);
});
