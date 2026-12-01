#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地英语词级卡拉 OK 字幕：faster-whisper -> SPL/LRC -> MP3 USLT。"""
import argparse
import math
import os
import re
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


# 仅处理显示空格；不修改识别出的单词、标点或词级时间。
def separator(left, right):
    if not left or not right:
        return ''
    if right[0] in ',.!?;:%)]}”’' or right.startswith(('-', '—', "n't", "'s", "'re", "'ve", "'ll", "'d", "'m")):
        return ''
    if left[-1] in '([{“‘$£€-' or left == "'":
        return ''
    return ' '


def render_text(words):
    out = ''
    prev = ''
    for _, _, text in words:
        out += separator(prev, text) + text
        prev = text
    return out


ABBREVIATIONS = {'mr.', 'mrs.', 'ms.', 'dr.', 'prof.', 'sr.', 'jr.', 'st.',
                 'vs.', 'etc.', 'e.g.', 'i.e.', 'a.m.', 'p.m.', 'u.s.', 'u.k.'}
PROTECTED_LEFT = set('a an the my your his her its our their this that these those '
                     'of to in on at for from with by into onto about as than '
                     'and or but so if because which who whose when while although '
                     'very really pretty quite just not no some any every each '
                     'i you he she it we they can could will would should must '
                     'have has had am is are was were do does did'.split())
CONNECTORS = set('but so because although while whereas which who when if since '
                 'unless yet and'.split())


def normalized(text):
    return text.lower().strip(' ,.!?;:\"\'“”‘’()[]')


def sentence_end(text):
    t = text.rstrip('\"\'”’)]}')
    if t.lower() in ABBREVIATIONS or re.fullmatch(r'(?:[A-Za-z]\.)+', t):
        return False
    if t.endswith(('...', '…')):
        return False
    return t.endswith(('.', '?', '!'))


def boundary_score(left, right, max_gap):
    """None 表示不宜切开；分值只用于比较候选位置，不是语法判定。"""
    l, r = left[2], right[2]
    if not separator(l, r):
        return None
    if sentence_end(l):
        return 100
    if normalized(l) in PROTECTED_LEFT:
        return None
    # 保护常见短语内部（包括 a lot of、at all 等）。
    if (normalized(l), normalized(r)) in {('lot','of'), ('lots','of'), ('kind','of'),
        ('sort','of'), ('out','of'), ('end','of'), ('according','to'),
        ('going','to'), ('used','to'), ('settled','down'), ('put','together')}:
        return None
    gap = right[0] - left[1]
    if gap >= max_gap:
        return 85
    if l.endswith((';', ':')):
        return 75
    if l.endswith(','):
        return 65
    if normalized(r) in CONNECTORS:
        return 55 + min(10, max(0, gap) * 20)
    if gap >= max_gap * 0.5:
        return 45
    return None


def group_words(words, max_chars=120, max_duration=15, max_gap=0.8):
    """自然边界优先；长度为软目标，无可靠边界则允许长段。"""
    words = list(words)
    if not words:
        return
    # 第一轮：完整句末、明显停顿。避免在保护位置或标点前切开。
    natural = []
    start = 0
    for i in range(1, len(words)):
        score = boundary_score(words[i-1], words[i], max_gap)
        if score is not None and score >= 85:
            natural.append(words[start:i])
            start = i
    natural.append(words[start:])
    # 第二轮：仅当长段有相对自然的候选边界时，才进行柔性分割。
    groups = []
    for chunk in natural:
        while len(render_text(chunk)) > max_chars or chunk[-1][1] - chunk[0][0] > max_duration:
            candidates = []
            for i in range(4, len(chunk)-3):
                score = boundary_score(chunk[i-1], chunk[i], max_gap)
                if score is None:
                    continue
                length = len(render_text(chunk[:i]))
                duration = chunk[i-1][1] - chunk[0][0]
                if length < max_chars * .35 and duration < max_duration * .35:
                    continue
                distance = abs(length / max_chars - .85) + abs(duration / max_duration - .85) * .35
                candidates.append((score - 35 * distance, i))
            if not candidates:
                break
            _, i = max(candidates)
            groups.append(chunk[:i])
            chunk = chunk[i:]
        groups.append(chunk)
    # 第三轮：短残段优先并回，但保留独立的短句（如 I don't know.）。
    i = 0
    while i < len(groups):
        g = groups[i]
        short = len(render_text(g).split()) <= 3
        if short and i > 0 and not sentence_end(groups[i-1][-1][2]):
            prev = groups[i-1]
            if g[0][0] - prev[-1][1] < max_gap * 1.5:
                prev.extend(g)
                groups.pop(i)
                continue
        if short and not sentence_end(g[-1][2]) and i+1 < len(groups):
            nxt = groups[i+1]
            if nxt[0][0] - g[-1][1] < max_gap * 1.5:
                groups[i] = g + nxt
                groups.pop(i+1)
                continue
        i += 1
    yield from groups


def transcribe_words(audio, args):
    from faster_whisper import WhisperModel
    print('[1/3] 加载模型（缓存缺失时可能下载）…', flush=True)
    model = WhisperModel(args.model, device=args.device,
                         compute_type=args.compute_type or ('int8' if args.device == 'cpu' else 'float16'),
                         local_files_only=args.offline)
    print('[2/3] 语音识别与逐词时间戳…', flush=True)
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
                blocks[-1][1] += separator(blocks[-1][1], text) + text
            else:
                blocks.append([t, text])
        if not blocks:
            continue
        # 相邻行重叠时保留真实起点，报告而非偷偷平移整个字幕。
        if blocks[0][0] < previous_end:
            print('警告：相邻字幕行时间重叠，请试听检查。', file=sys.stderr)
        end = max(ticks(max(w[1] for w in group)), blocks[-1][0] + 1)
        previous_end = end
        parts = []
        prev = ''
        for t, text in blocks:
            parts.append(separator(prev, text) + fmt(t) + text)
            prev = text
        spl.append(''.join(parts) + ' ' + fmt(end))
        plain.append(fmt(blocks[0][0]) + render_text(group))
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
    ap.add_argument('--max-chars', type=int, default=120)
    ap.add_argument('--max-duration', type=float, default=15)
    ap.add_argument('--max-gap', type=float, default=0.8)
    ap.add_argument('--title', default=None)
    ap.add_argument('--artist', default='')
    ap.add_argument('--no-embed', action='store_true')
    args = ap.parse_args()
    if min(args.max_chars, args.max_duration, args.max_gap) <= 0:
        ap.error('分段参数必须大于零')
    audio = Path(args.audio).expanduser() if args.audio else find_latest_audio(Path(__file__).resolve().parent)
    if audio is None or not audio.is_file():
        ap.error('没有找到音频，请提供路径或将原始音频放入脚本目录')
    print(f'输入: {audio}\n模型: {args.model} | 设备: {args.device} | VAD: {args.vad}', flush=True)
    words = transcribe_words(audio, args)
    if not words:
        sys.exit('未识别到语音，不生成字幕。')
    print('[3/3] 自然分段与字幕输出…', flush=True)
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
