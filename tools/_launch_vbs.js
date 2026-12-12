// 隐藏窗口启动链路静态回归：只读文件，不执行 vbs / 不建快捷方式。
// 口径：快捷方式 → wscript(GUI 宿主) → launch.vbs → pythonw；run.bat 仅手动维护。
// 用法：node tools/_launch_vbs.js
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const read = (p) => fs.readFileSync(path.join(ROOT, p), 'utf8');

let passed = 0, failed = 0;
function ok(cond, name, extra) {
  if (cond) { passed += 1; }
  else { failed += 1; console.log('  FAIL ' + name + (extra ? '  << ' + extra : '')); }
}
function eq(a, b, name) { ok(a === b, name, `got=${JSON.stringify(a)} want=${JSON.stringify(b)}`); }

const vbsBuf = fs.readFileSync(path.join(ROOT, 'launch.vbs'));
const vbs = vbsBuf.toString('utf8');
const bat = read('run.bat');
const py = read('tools/make_shortcut.py');

// ---- A. launch.vbs：GUI 宿主、隐藏调用、失败可见 ----
eq(/[^\x00-\x7F]/.test(vbs), false, 'vbs 纯 ASCII（wscript 按 ANSI 代码页读，中文提示会乱码）');
const crlf = (vbs.match(/\r\n/g) || []).length;
eq((vbs.match(/(?<!\r)\n/g) || []).length, 0, 'vbs 无孤立 LF（Windows 脚本宿主用 CRLF）');
ok(crlf >= 15, 'vbs 使用 CRLF 换行');
ok(/Option Explicit/.test(vbs), 'vbs 启用 Option Explicit');
ok(/CreateObject\("WScript\.Shell"\)/.test(vbs), '用 WScript.Shell 起进程');
ok(!/Environment\("PROCESS"\)/.test(vbs), '日常启动不设置进程级环境变量（已无需 bat 静默层）');
ok(!/GARDEN_SILENT/.test(vbs), '不向 pythonw 传 bat 专用的 GARDEN_SILENT');
ok(/sh\.Run\([^\n]*, 0, True\)/.test(vbs), 'venv 探测 / 重建子进程隐藏窗口并等待退出码');
ok(/sh\.Run Q\(venvPy\) & " " & Q\(root & "\\main\.py"\) & " --window", 1, False/.test(vbs),
  'venv 可用后直接以 GUI 子系统 pythonw 启动 main.py --window');
const normalPath = vbs.match(/Option Explicit[\s\S]*?Function Q/)[0]
  .split(/\r?\n/).filter((line) => !line.trim().startsWith("'")).join('\n');
ok(!/sh\.Run[^\r\n]*run\.bat/i.test(normalPath),
  '正常启动调用不经过 run.bat');
ok(/If rc <> 0 Then/.test(vbs) && /MsgBox/.test(vbs), 'venv 重建失败时弹窗，不静默挂死');
ok(/Run run\.bat manually/.test(vbs), '失败提示指向手动维护入口');

// ---- B. run.bat：静默模式、核心链路未动 ----
eq((bat.match(/if not defined GARDEN_SILENT pause/g) || []).length, 3, '三处 pause 条件化');
eq((bat.match(/^\s*pause\s*$/gm) || []).length, 0, '无裸 pause（隐藏窗口下会永久挂住）');
ok(/GARDEN_SILENT=1/.test(bat), '头部写明静默模式来源');
ok(/start "" "%VENV_PY%" "%ROOT%main\.py" --window/.test(bat), '仍用 pythonw 启动 main.py --window');
ok(bat.includes('%PYCMD% -m venv'), 'venv 自动重建保留');
ok(bat.includes('pip install -r "%ROOT%requirements.txt"'), '依赖安装保留');
ok(bat.includes('where py'), 'Python 探测保留');
ok(bat.includes('exit /b 0'), '正常启动后立即退出 bat');

// ---- C. make_shortcut.py：目标切换、其余属性不变 ----
ok(py.includes('import os'), '引入 os 以定位 SystemRoot');
ok(py.includes('ROOT / "launch.vbs"'), '优先检测 launch.vbs');
ok(py.includes('System32'), '目标为系统脚本宿主');
ok(py.includes('return host, f') && py.includes('{vbs}'), '参数带引号传给 vbs');
ok(py.includes('target, args = launcher()'), 'create 解包 (目标, 参数)');
ok(py.includes('link.Arguments = args'), '快捷方式写入参数');
ok(!py.includes('if target.suffix.lower() == ".bat"'), '旧 bat 分支已删');
ok(py.includes('return bat, ""'), 'vbs 缺失时回退 run.bat');
ok(py.includes('return exe, "main.py --window"'), '最终兜底仍带 --window');
ok(py.includes('link.WorkingDirectory = str(ROOT)'), '工作目录未变');
ok(py.includes('link.IconLocation = f"{icon},0"'), '快捷方式写入指纹图标副本');
ok(py.includes('link.WindowStyle = 1'), '窗口样式未变');
ok(py.includes('hashlib.md5(ICON.read_bytes())'), '图标按源文件内容计算指纹');
ok(py.includes('ICON_CACHE / f"app-{digest}.ico"'), '快捷方式使用带指纹的图标副本刷新缓存');
ok(py.includes('for old in ICON_CACHE.glob("app-*.ico")'), '生成新指纹时清理旧图标副本');

console.log(`${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
