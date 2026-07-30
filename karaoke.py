#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
karaoke.py —— 本地词级卡拉OK字幕一条龙（零额度，全程离线）

做的事：
  1. 用 faster-whisper 转写音频，直接拿到每个词的 start/end（词级时间戳）
  2. 生成椒盐音乐 SPL 逐字歌词（方括号内联时间戳，行尾补收尾时间戳）
  3. 生成行级 LRC（给爱奇艺/网易云等只认整句高亮的播放器兜底）
  4. 把 SPL 内嵌进 MP3 的 ID3(USLT) 标签 —— 单文件交付

依赖（一次性，纯 pip，无需 ffmpeg/espeak/WSL）：
    pip install faster-whisper mutagen

用法：
    python karaoke.py 音频.mp3
    python karaoke.py 音频.mp3 --model small.en        # 默认 small.en，可换 base.en / medium.en
    python karaoke.py 音频.mp3 --lang en --no-embed     # 只出 lrc 不内嵌

输出（和输入同目录、同名）：
    音频.mp3              ← 原文件不动
    音频_karaoke.mp3      ← 内嵌逐字歌词的单文件
    音频.lrc              ← 逐字 SPL（椒盐用）
    音频_逐行.lrc         ← 行级（其它播放器用）
"""

import argparse
import os
import shutil
import sys


def fmt(s: float) -> str:
    """秒 -> [mm:ss.xx]（百分之一秒，椒盐 SPL/LRC 通用格式，分隔符是点不是冒号）"""
    s = max(0.0, s)
    m = int(s) // 60
    sec = s - m * 60
    return f"[{m:02d}:{sec:05.2f}]"


def transcribe_words(audio_path, model_size, lang):
    """返回 [ (line_start, line_end, [(word_start, word_text), ...]), ... ]
    每个 whisper segment 天然就是一行，segment.words 给词级时间。"""
    from faster_whisper import WhisperModel

    # CPU + int8 最省内存，适合无独显的笔记本；有 N 卡可改 device="cuda"
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, info = model.transcribe(
        audio_path,
        language=lang,
        word_timestamps=True,   # 关键：开词级时间戳
        vad_filter=True,        # 过滤长静音，时间轴更干净
        beam_size=5,
    )
    print(f"检测语言: {info.language} (p={info.language_probability:.2f})")

    lines = []
    for seg in segments:
        words = getattr(seg, "words", None)
        if not words:
            # 极少数 segment 没词级数据时，整句当一个"词"，用 segment 时间
            lines.append((seg.start, seg.end, [(seg.start, seg.text.strip())]))
            continue
        wlist = []
        for w in words:
            txt = w.word.strip()        # faster-whisper 的 word 带前导空格，要 strip
            if not txt:
                continue
            wlist.append((float(w.start), txt))
        if not wlist:
            continue
        line_start = wlist[0][0]
        line_end = float(seg.end)
        lines.append((line_start, line_end, wlist))
        print(f"  [{fmt(line_start)}] {' '.join(t for _, t in wlist)}")
    return lines


def enforce_monotonic(line_start, line_end, wlist):
    """保证词时间在 [line_start, line_end) 内严格递增（椒盐要求递增，否则忽略该标记）"""
    fixed = []
    prev = line_start - 0.001
    for b, w in wlist:
        b = min(max(b, line_start), line_end - 0.01)
        if b <= prev:
            b = prev + 0.01
        fixed.append((b, w))
        prev = b
    return fixed


def build_spl(lines, title, artist):
    out = [f"[ti:{title}]", f"[ar:{artist}]", "[al:English Shadowing]"]
    for ls, le, wlist in lines:
        wlist = enforce_monotonic(ls, le, wlist)
        parts = [f"{fmt(b)}{w}" for b, w in wlist]
        out.append(" ".join(parts) + f" {fmt(le)}")   # 行尾收尾时间戳
    return "\n".join(out) + "\n"


def build_plain(lines, title, artist):
    out = [f"[ti:{title}]", f"[ar:{artist}]"]
    for ls, le, wlist in lines:
        text = " ".join(w for _, w in wlist)
        out.append(f"{fmt(ls)}{text}")
    return "\n".join(out) + "\n"


def embed_uslt(mp3_path, lyrics_text):
    from mutagen.id3 import ID3, USLT, ID3NoHeaderError
    try:
        tags = ID3(mp3_path)
    except ID3NoHeaderError:
        tags = ID3()
    tags.delall("USLT")
    tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics_text))
    tags.save(mp3_path)


def find_latest_audio():
    """自动找最新的音频文件（.mp3 或其它常见音频格式）"""
    audio_exts = ('.mp3', '.wav', '.m4a', '.flac', '.ogg')
    files = []
    for ext in audio_exts:
        files.extend([f for f in os.listdir('.') if f.lower().endswith(ext)])
    if not files:
        return None
    return max(files, key=lambda f: os.path.getmtime(f))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio", nargs='?', default=None, help="输入音频（不指定则自动找最新的）")
    ap.add_argument("--model", default="small.en",
                    help="faster-whisper 模型: tiny.en/base.en/small.en/medium.en（默认 small.en）")
    ap.add_argument("--lang", default="en", help="语言代码（默认 en）")
    ap.add_argument("--title", default=None)
    ap.add_argument("--artist", default="")
    ap.add_argument("--no-embed", action="store_true", help="不内嵌，只生成 lrc")
    args = ap.parse_args()

    audio = args.audio or find_latest_audio()
    if not audio:
        sys.exit("没有找到音频文件，请指定音频路径或把音频文件放在当前目录")
    if not os.path.isfile(audio):
        sys.exit(f"找不到文件: {audio}")
    stem, ext = os.path.splitext(audio)
    base = os.path.basename(stem)
    title = args.title or base

    print(f"== 转写中（{args.model}, CPU/int8）… 首次运行会下载模型，请保持联网 ==")
    lines = transcribe_words(audio, args.model, args.lang)
    if not lines:
        sys.exit("没有转写到任何内容。")
    nwords = sum(len(w) for _, _, w in lines)
    print(f"== 完成: {len(lines)} 行 / {nwords} 词 ==")

    spl = build_spl(lines, title, args.artist)
    plain = build_plain(lines, title, args.artist)

    spl_path = stem + ".lrc"
    plain_path = stem + "_逐行.lrc"
    with open(spl_path, "w", encoding="utf-8") as f:
        f.write(spl)
    with open(plain_path, "w", encoding="utf-8") as f:
        f.write(plain)
    print(f"写出逐字 SPL: {spl_path}")
    print(f"写出行级 LRC: {plain_path}")

    if not args.no_embed and ext.lower() == ".mp3":
        out_mp3 = stem + "_karaoke.mp3"
        shutil.copy(audio, out_mp3)
        embed_uslt(out_mp3, spl)
        print(f"写出内嵌单文件: {out_mp3}")
    elif ext.lower() != ".mp3":
        print("（输入非 .mp3，跳过内嵌；把同名 .lrc 和音频放一起即可被椒盐读取）")

    print("全部完成。")


if __name__ == "__main__":
    main()
