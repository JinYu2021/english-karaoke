#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地英语词级卡拉 OK 字幕：faster-whisper -> SPL/LRC -> MP3 USLT。"""
import argparse
import math
import os
from pathlib import Path
import shutil
import sys


def ticks(seconds):
    if not math.isfinite(seconds):
        raise ValueError('无效时间戳')
    return max(0, int(seconds * 100 + 0.5))


def fmt(t):
    minutes, rest = divmod(t, 6000)
    seconds, hundredths = divmod(rest, 100)
    return f'[{minutes:02d}:{seconds:02d}.{hundredths:02d}]'


def group_words(words, max_chars=90, max_duration=12, max_gap=0.65):
    """保留识别顺序及文字，仅按标点、长度、停顿分行。"""
    group = []
    for word in words:
        start, end, text = word
        if group and (start - group[-1][1] > max_gap
                      or end - group[0][0] > max_duration
                      or len(' '.join(w[2] for w in group)) + 1 + len(text) > max_chars):
            yield group
            group = []
        group.append(word)
        if text.rstrip('\"\'”’)]').endswith(('.', '?', '!')):
            yield group
            group = []
    if group:
        yield group


def transcribe_words(audio, args):
    from faster_whisper import WhisperModel
    model = WhisperModel(args.model, device=args.device,
                         compute_type=args.compute_type or ('int8' if args.device == 'cpu' else 'float16'),
                         local_files_only=args.offline)
    segments, info = model.transcribe(str(audio), language=args.lang,
        word_timestamps=True, vad_filter=args.vad, beam_size=5)
    print(f'检测语言: {info.language} (p={info.language_probability:.2f})')
    words = []
    for seg in segments:
        items = []
        for w in seg.words or []:
            text = w.word.strip()
            if text and w.start is not None and w.end is not None and math.isfinite(w.start) and math.isfinite(w.end):
                items.append((float(w.start), max(float(w.start), float(w.end)), text))
            elif text:
                # 不丢弃文字；整段退回真实的段级时间，而非虚构词级时间。
                items = []
                break
        if not items and seg.text.strip():
            print('警告：缺少可靠词级时间戳，保留整段文本。', file=sys.stderr)
            items = [(float(seg.start), float(seg.end), seg.text.strip())]
        words.extend(items)
        print(seg.text.strip(), flush=True)
    return words


def build_lyrics(groups, title, artist):
    spl = [f'[ti:{title}]', f'[ar:{artist}]', '[al:English Listening]']
    plain = spl[:2]
    previous_end = -1
    for group in groups:
        # 在最终百分之一秒精度上校验，重复/逆序起点合并为一个高亮块，
        # 避免捏造逐词时间或把最后一个词推到行尾之外。
        blocks = []
        for start, end, text in group:
            t = ticks(start)
            if blocks and t <= blocks[-1][0]:
                blocks[-1][1] += ' ' + text
            else:
                blocks.append([t, text])
        if not blocks:
            continue
        # 相邻行重叠时保留真实起点，报告而非偷偷平移整个字幕。
        if blocks[0][0] < previous_end:
            print('警告：相邻字幕行时间重叠，请试听检查。', file=sys.stderr)
        end = max(ticks(max(w[1] for w in group)), blocks[-1][0] + 1)
        previous_end = end
        spl.append(' '.join(fmt(t) + text for t, text in blocks) + ' ' + fmt(end))
        plain.append(fmt(blocks[0][0]) + ' '.join(w[2] for w in group))
    return '\n'.join(spl) + '\n', '\n'.join(plain) + '\n'


def embed_uslt(mp3, lyrics):
    from mutagen.id3 import ID3, USLT, ID3NoHeaderError
    try:
        tags = ID3(mp3)
    except ID3NoHeaderError:
        tags = ID3()
    tags.delall('USLT')
    tags.delall('SYLT')
    tags.add(USLT(encoding=3, lang='eng', desc='', text=lyrics))
    tags.save(mp3)


def find_latest_audio(directory):
    files = [p for p in Path(directory).iterdir() if p.is_file()
             and p.suffix.lower() in {'.mp3', '.wav', '.m4a', '.flac', '.ogg'}
             and not p.stem.lower().endswith(('_karaoke', '.lyrics'))]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('audio', nargs='?', help='音频路径；省略则取脚本目录最新原始音频')
    ap.add_argument('--model', default='medium.en')
    ap.add_argument('--lang', default='en')
    ap.add_argument('--device', choices=['cpu', 'cuda'], default='cpu')
    ap.add_argument('--compute-type', default=None)
    ap.add_argument('--vad', action='store_true', help='启用 VAD；默认关闭，减少误删语音风险')
    ap.add_argument('--offline', action='store_true', help='仅使用已下载模型')
    ap.add_argument('--max-chars', type=int, default=90)
    ap.add_argument('--max-duration', type=float, default=12)
    ap.add_argument('--max-gap', type=float, default=0.65)
    ap.add_argument('--title', default=None)
    ap.add_argument('--artist', default='')
    ap.add_argument('--no-embed', action='store_true')
    args = ap.parse_args()
    if min(args.max_chars, args.max_duration, args.max_gap) <= 0:
        ap.error('分段参数必须大于零')
    audio = Path(args.audio).expanduser() if args.audio else find_latest_audio(Path(__file__).resolve().parent)
    if audio is None or not audio.is_file():
        ap.error('没有找到音频，请提供路径或将原始音频放入脚本目录')
    print(f'输入: {audio}\n模型: {args.model} | 设备: {args.device} | VAD: {args.vad}')
    words = transcribe_words(audio, args)
    if not words:
        sys.exit('未识别到语音，不生成字幕。')
    groups = list(group_words(words, args.max_chars, args.max_duration, args.max_gap))
    spl, plain = build_lyrics(groups, args.title or audio.stem, args.artist)
    spl_path = audio.with_suffix('.lrc')
    plain_path = audio.with_name(audio.stem + '_逐行.lrc')
    spl_path.write_text(spl, encoding='utf-8')
    plain_path.write_text(plain, encoding='utf-8')
    print(f'生成: {spl_path}\n生成: {plain_path}')
    if not args.no_embed and audio.suffix.lower() == '.mp3':
        out = audio.with_name(audio.stem + '_karaoke.mp3')
        temp = out.with_name(out.name + '.tmp')
        try:
            shutil.copy2(audio, temp)
            embed_uslt(temp, spl)
            os.replace(temp, out)
        finally:
            if temp.exists():
                temp.unlink()
        # 内嵌不生效时也可直接读取同名外置歌词。
        out.with_suffix('.lrc').write_text(spl, encoding='utf-8')
        print(f'生成: {out}\n生成: {out.with_suffix(".lrc")}')
    elif audio.suffix.lower() != '.mp3':
        print('非 MP3 输入，仅生成外置歌词。')
    print(f'完成：{len(groups)} 行；原始音频未修改。')


if __name__ == '__main__':
    main()
