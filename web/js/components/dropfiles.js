window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 从一次拖放的 DataTransfer 里取出「这次到底拖了哪些文件」。
//
// 两条通道都要看：外部拖放源给文件的方式并不统一——有的只填 files，有的只填
// items（压缩包管理器、部分 FTP / 资源管理器外壳）。只看一条就会表现成「拖进来
// 了但什么都没导入」，而且没有任何报错可循。

function filesFrom(dataTransfer) {
  const list = Array.from((dataTransfer && dataTransfer.files) || []);
  const items = dataTransfer && dataTransfer.items ? Array.from(dataTransfer.items) : [];
  const dirFiles = new Set();
  let dirs = 0;
  items.forEach((item, index) => {
    if (!item) return;
    let entry = null;
    try {
      entry = item.webkitGetAsEntry ? item.webkitGetAsEntry() : null;
    } catch (err) {
      entry = null;                              // 判不出目录就按文件走，宁可试一次
    }
    if (entry && entry.isDirectory) {
      dirs += 1;
      if (list[index]) dirFiles.add(list[index]);   // 同一项在 files 里的副本，别当文件收
    }
  });
  // 以 files 为优先：它是这次拖放的权威清单，顺序稳、同名文件不会互相吞掉。
  // 只有 files 是空的时候才退到 items.getAsFile()——那条路拿到的对象身份不稳，
  // 一上来就用它做去重会误杀「同名同大小的两个文件」。
  if (list.length) return { files: list.filter((file) => !dirFiles.has(file)), dirs };

  const out = [];
  items.forEach((item) => {
    if (!item || (item.kind && item.kind !== 'file') || !item.getAsFile) return;
    try {
      const file = item.getAsFile();
      if (file) out.push(file);
    } catch (err) {
      /* 单个项拿不到就跳过，剩下的照收 */
    }
  });
  return { files: out, dirs };
}

/* 松手时一个文件都没读到，光说「没读到」等于什么都没说：可能是壳没给 bytes，
   也可能是 items 里有但拿不到 File。把原始形状原样报出来，一眼能看出卡在哪。 */
function shapeOf(dataTransfer) {
  const count = (list) => Array.from(list || []).length;
  const types = Array.from((dataTransfer && dataTransfer.types) || []);
  const kinds = Array.from((dataTransfer && dataTransfer.items) || [])
    .map((item) => (item && item.kind) || '?').join('/') || '无';
  return `files=${count(dataTransfer && dataTransfer.files)} `
    + `items=${count(dataTransfer && dataTransfer.items)}(${kinds}) `
    + `types=${types.join('/') || '空'}`;
}

G.dropfiles = { filesFrom, shapeOf };
})(window.Garden);
