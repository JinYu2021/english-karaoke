# English Karaoke v2.1

保留原版 faster-whisper + 椒盐音乐 SPL + MP3 USLT 内嵌流程。默认 medium.en、CPU/int8，默认关闭 VAD（可开启对照测试），首次下载模型需要联网。

## VS Code / Windows

在项目文件夹打开终端：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe karaoke.py "音频.mp3"
```

也可选择 .venv Python 解释器，将音频放在脚本目录，点击 VS Code 的 Run Python File。无参数时自动选择脚本目录中最新的原始音频，排除 `_karaoke` 和 `.lyrics` 成品。

## 可选参数

```powershell
python karaoke.py "音频.mp3" --model medium
python karaoke.py "音频.mp3" --model small.en
python karaoke.py "音频.mp3" --vad
python karaoke.py "音频.mp3" --offline
python karaoke.py "音频.mp3" --no-embed
python karaoke.py "音频.mp3" --device cuda
```

CUDA 需要兼容的 NVIDIA GPU 和 CUDA/cuDNN 环境；Intel OpenVINO GPU 加速不能直接用于此脚本。默认 CPU 不需 GPU。`medium.en` 与 Audacity 的 `medium` 不完全相同，结果可能有差异。关闭 VAD 也不保证更准确，遇到长静音或背景音乐可对照测试。

## 输出

- `音频.lrc`：椒盐 SPL，方括号内联时间戳
- `音频_逐行.lrc`：普通 LRC
- `音频_karaoke.mp3`：内嵌 SPL 的 MP3 副本
- `音频_karaoke.lrc`：与成品同名的外置备用字幕

原始音频不修改；同名生成文件会被覆盖。非 MP3 仅输出外置歌词。

## 分段与时间戳

默认 `--max-chars 120 --max-duration 15 --max-gap 0.8`。先按句末标点与明显停顿分段，再对长段寻找较自然的候选边界，最后检查过短残段。长度和时长为柔性目标；没有合适边界时保留长段，由播放器自动换行。保护常见冠词、介词、连词与后接材料，处理常见缩写、撇号、连字符及标点空格；不增删原始文字或标点。仅使用 Python 标准库规则，不保证所有语法边界正确。原始 Whisper 分段不作为强制边界。重复或逆序词时间合并高亮块，保留文字；缺失词级时间时回退至段级时间。结束时间优先使用最后一组实际词时间，必要时保证至少 0.01 秒间隔。相邻行重叠会提示。仍可能发生语音识别漏词，需参考原音频和字幕纠错。

## v2.1 测试说明

已通过 Python 语法检查，并使用此前逐行 LRC 的实际文本配合模拟词级时间戳进行回归测试；未运行真实音频转录或椒盐音乐播放测试。SPL 仍使用方括号时间戳和行尾结束时间。现有 medium.en 缓存及依赖可直接复用。终端新增三个阶段提示。
