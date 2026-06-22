# English Karaoke 本地英语逐字卡拉OK工具

把英语音频转成"逐字点亮"的卡拉OK字幕，用于精读跟读。
本地运行、离线、无需 GPU。

## 功能
- 用 faster-whisper 转写音频，直接得到词级时间戳
- 生成椒盐音乐 SPL 逐字歌词（方括号内联时间戳）
- 同时输出行级 LRC（兼容只支持整句高亮的播放器）
- 将逐字歌词内嵌进 MP3（ID3/USLT），输出单文件

## 环境要求
- Python 3.9+
- 依赖：faster-whisper、mutagen（不需要 PyTorch / ffmpeg / espeak）

## 安装
python -m venv .venv

..venv\Scripts\Activate.ps1        # Windows PowerShell

pip install -r requirements.txt
## 用法
python karaoke.py "音频.mp3"                    # 默认 small.en

python karaoke.py "音频.mp3" --model medium.en  # 更准更慢

python karaoke.py "音频.mp3" --no-embed         # 只出 lrc 不内嵌
## 模型档位（int8 体积）
| 模型 | 体积 | 说明 |
|------|------|------|
| tiny.en  | ~40MB  | 最快，验证流程用 |
| base.en  | ~75MB  | 快 |
| small.en | ~245MB | 日常够用（标准发音素材推荐） |
| medium.en| ~1.5GB | 更准，CPU 上较慢 |

带 `.en` 为英语专用版，转英语更快更准。

## 输出
- `音频_karaoke.mp3` — 内嵌逐字歌词的单文件
- `音频.lrc` — 逐字 SPL（椒盐音乐逐词点亮）
- `音频_逐行.lrc` — 行级 LRC（爱奇艺/网易云等）

## 播放
用椒盐音乐（Salt Player）打开 `_karaoke.mp3`，逐词点亮。
若内嵌未生效，把同名 `.lrc` 与音频放同目录，并在歌词设置中开启逐字模式。

## 注意
- 首次用某模型会从 HuggingFace 下载，需联网；下载慢可设镜像
  `$env:HF_ENDPOINT = "https://hf-mirror.com"`（镜像与代理勿叠加）。
- 转写可能听错人名/专名/数字，可对照原文修正 `.lrc` 后重嵌。