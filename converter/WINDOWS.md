# Lumet Studio · Windows x64

适用于 Windows 10 / 11 的 64 位 Intel 或 AMD 电脑。使用 Microsoft Edge WebView2 和 WebGL2 显示调色工作区，全尺寸显影使用多线程 CPU。Windows 和 Mac 共用相机配置、照片格调、LUT 和显影计算代码。CPU 与 Metal 的浮点计算会有细微差异，导出速度取决于处理器。

## 安装与使用

1. [下载 Windows x64 便携版](https://github.com/JAY201368/Lumet/releases/download/v2.1.2/Lumet-2.1.2-Windows-x64.zip)，完整解压到本地磁盘，保留 `Lumet.exe` 旁边的 `_internal` 文件夹。双击 `Lumet.exe` 启动。程序未做代码签名。
2. 电脑需要支持 WebGL2 的图形驱动、.NET Framework 4.8 和 [Microsoft Edge WebView2 运行时](https://developer.microsoft.com/microsoft-edge/webview2/)。若缺少 WebView2，可从微软页面安装 Evergreen x64。Python、ExifTool、Perl、RAW 编码器和显影组件已随包提供。照片在本机处理。
3. 用 `Ctrl+O` 导入 Nikon Zf NEF 或 Panasonic DC-S5M2 RW2，也可从文件资源管理器拖入照片或文件夹。按 `Ctrl+L` 打开 LUT 库，可叠加两层 33³ 的 `.cube`。按 `Ctrl+Z` 撤销，`Ctrl+Shift+Z` 重做，按住 `Alt` 测光。
4. 选择本地 NTFS 输出目录，用 `Ctrl+Enter` 导出。支持仅 JPG、RW2 + JPG、仅 RW2。原生 RW2 跳过转换。为避免覆盖已有文件，输出需要硬链接，FAT32 和 exFAT 不适用。

设置和 LUT 库位于 `%LOCALAPPDATA%\Lumet`，启动异常日志为该目录的 `startup.log`。升级时请整体替换程序文件夹。当前包为 x64 架构。

## 命令行

在解压目录中用 PowerShell 调用随包附带的 Python，可直接看到进度和错误。显影命令的输出目录需已存在。

```powershell
.\_internal\python.exe -X utf8 -B .\_internal\app.py --cli "D:\照片" -o "D:\输出"
.\_internal\python.exe -X utf8 -B .\_internal\app.py --develop "D:\照片\样本.NEF" -o "D:\输出" --output-mode jpg_only --style natural
```

`Lumet.exe` 也接受上述应用参数。作为窗口程序，它可能不显示控制台输出。可用 `Start-Process .\Lumet.exe -ArgumentList '--self-test smoke.json' -Wait` 写出自检报告，或用 `--window-test window.json` 打开窗口检查 WebView2、WebGL2、原生文件选择接口和工作区加载，检查结束自动关闭。

## 从仓库构建

使用 Python 3.12 和 pip。在 Windows 上双击 `converter\build-windows.cmd`，或从仓库根目录执行以下命令。构建过程下载固定版本的 Zig 编译器、Windows Python 嵌入包、ExifTool 13.59 x64 及 Python 依赖。成品位于 `converter/dist/Lumet-Windows-x64.zip`。

```powershell
py -3.12 converter/windows/build.py
py -3.12 converter/windows/build.py --sample "D:\样本\全幅.NEF" --rw2 "D:\样本\原生.RW2"
```

第一条命令在 Windows 上将应用复制到含中文和空格的临时路径，检查启动、内置资源、编码器、合成 RAW 显影、JPG 和原生窗口。第二条命令还会验证真实样片、RW2 全量回读、同名另存与原片哈希。Windows 本机构建的验收结果在 `windows-validation.json`。仓库的 **Build Windows x64** 工作流可手动运行。

macOS 或 Linux 可用 `python3.12 converter/windows/build.py` 交叉构建。交叉构建不生成 Windows 本机验收记录。将成品解压到 Windows 后，可在源码目录执行 `py -3.12 converter/windows/verify.py --app "D:\Lumet\Lumet.exe"`，也支持上述两项样片参数。

组件与许可见 `THIRD_PARTY_NOTICES.md`。Windows 包采用 [ExifTool 13.59 x64 官方归档](https://sourceforge.net/projects/exiftool/files/exiftool-13.59_64.zip/download)，并附带原许可文件。
