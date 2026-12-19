"""Ghép nhạc nền từ nhiều đoạn ngắn (10–15 s) lấy ở các vị trí ngẫu nhiên, nối mềm,
thay cho một đoạn nhạc dài liền mạch (giảm rủi ro bị nhận diện bản quyền)."""
import os, random, subprocess

# Bài bị YouTube Content ID nhận/chặn (kiểm tra 19/12/2026) — không dùng nữa.
# AudioBay "Tết Nguyên Đán Việt Nam" (chặn toàn cầu) + toàn bộ nhạc Sub Clair ("Casio Retro Background" bị chặn).
BLOCKED = {
    '1rwvOI_sXj45ARb0PA9AZ1FjcsS1MUEJs',  # audiobay tet-nguyen-dan
    '1VP4QXu0MO6hpw1AheWoD2p0d3QXVSHrv',  # sub_clair lofi-study
    '1f9qOXxsv9sH3ave6nRuxpvOuT-7Q0lZd',  # sub_clair synthwave
    '1HkO84NhLN5m1IGhLdhHdf34OMjnIitIg',  # sub_clair focus
    '1JiQND9ma3myV9ZQQIpE2GRaxHYEqjId3',  # sub_clair background-music
}
# Bài còn dùng được (chưa thấy bị nhận bản quyền)
SAFE = [
    '1_7YcS0YodsvMvxdX3E8T8xAUHoOBHLpp',  # atlasaudio wedding-entrance
    '1c17jAxZ_MlHq5MpHyph-DpA3S9v3hI9c',  # nastelbom background-music
    '16n7tl1UPlxqzYvsfp-ishweles0Ecnx3',  # khuc-trong-ra-tran
    '1P0tx51iiZYy9Twk90qCwFrSf8PwzDiB5',  # ban-nhac-cho-trinh-dien
]


def safe_ids(raw, seed=None, n=1):
    """Lọc bỏ bài bị chặn; nếu không còn bài nào thì lấy ngẫu nhiên từ SAFE."""
    ids = [x.strip() for x in str(raw or '').split(',') if x.strip() and x.strip() not in BLOCKED]
    if not ids and raw:
        ids = random.Random(seed).sample(SAFE, min(n, len(SAFE)))
    return ids


def _dur(p):
    try:
        return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                              '-of', 'csv=p=0', p]).decode().strip())
    except Exception:
        return 0.0


def build(tracks, total, out, workdir, clip_min=10.0, clip_max=15.0, xf=1.2, seed=None, log=print):
    """tracks: danh sách tệp nhạc. Trả về đường dẫn tệp .wav dài >= total, hoặc None nếu lỗi."""
    rnd = random.Random(seed)
    tr = [(p, _dur(p)) for p in tracks if p and os.path.exists(p)]
    tr = [(p, d) for p, d in tr if d >= clip_min + 2]
    if not tr:
        return None
    clips, got, last = [], 0.0, None
    k = 0
    while got < total + xf and k < 60:
        cands = [t for t in tr if t != last] or tr
        p, d = rnd.choice(cands); last = (p, d)
        L = min(rnd.uniform(clip_min, clip_max), d - 1)
        st = rnd.uniform(min(3.0, d - L - 0.5), max(min(3.0, d - L - 0.5), d - L - 0.5))
        cp = os.path.join(workdir, f'mclip{k}.wav')
        r = subprocess.call(['ffmpeg', '-y', '-loglevel', 'error', '-ss', f'{st:.2f}', '-t', f'{L:.2f}', '-i', p,
                             '-ac', '2', '-ar', '44100',
                             '-af', f'afade=t=in:d=0.4,afade=t=out:st={L - 0.4:.2f}:d=0.4', cp])
        if r == 0 and os.path.exists(cp):
            clips.append(cp); got += L - (xf if clips[1:] else 0)
        k += 1
    if not clips:
        return None
    if len(clips) == 1:
        os.replace(clips[0], out); return out
    cmd = ['ffmpeg', '-y', '-loglevel', 'error']
    for c in clips:
        cmd += ['-i', c]
    f, prev = [], '[0:a]'
    for i in range(1, len(clips)):
        lab = f'[x{i}]'
        f.append(f'{prev}[{i}:a]acrossfade=d={xf}:c1=tri:c2=tri{lab}'); prev = lab
    cmd += ['-filter_complex', ';'.join(f), '-map', prev, out]
    if subprocess.call(cmd) != 0:
        return None
    log(f'Nhạc nền: ghép {len(clips)} đoạn ngắn từ {len(tr)} bài, {_dur(out):.1f}s')
    return out
