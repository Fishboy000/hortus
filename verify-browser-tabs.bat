@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo   浏览器多标签 · 肉眼检查
echo.
echo   开始前：花园窗口必须是关着的。
echo   已经开着的话请先关掉——单实例只会叫回旧窗口，跑的还是旧代码。
echo.
echo   启动后按这个顺序看：
echo     1. 顶栏点「浏览器」，地址栏输入 baidu.com 回车。
echo     2. 点任意搜索结果：应出现第二个标签，不能弹出外部浏览器。
echo     3. 点标签条上的「＋」，输入 example.com 回车：
echo        第三个标签，标题应是 Example Domain。
echo     4. 来回点标签：页面不重新加载（滚动位置保留），地址栏跟着换。
echo     5. 点标签上的 x：自动切到右邻居；
echo        全部关完应回到起始页，标签条只剩一个。
echo     6. 切回笔记再切回浏览器：开着的标签都还在。
echo.
pause
start "" wscript.exe "%~dp0launch.vbs"
exit /b 0
