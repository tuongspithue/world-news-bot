"""Ô người dẫn (video ngắn chạy vòng) cho video phân tích và bản tin.

Giọng nữ → reel/host_f.mp4, giọng nam → reel/host.mp4. Viền vàng bo góc, bóng đổ, nhãn nhỏ "AI".
"""
import os, subprocess
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ACC = (255, 210, 63)
FEMALE = ('Aria', 'Jenny', 'Sonia', 'Ava', 'Emma', 'Michelle', 'Libby', 'Natasha', 'Clara', 'Sara', 'Ana',
          'Neerja', 'Maisie', 'Molly', 'Hazel', 'HoaiMy', 'Xiaoxiao', 'Nanami')


def is_female(voice):
    return any(n in str(voice or '') for n in FEMALE)


def host_path(voice):
    for name in (('host_f.mp4', 'host.mp4') if is_female(voice) else ('host.mp4', 'host_f.mp4')):
        p = os.path.join(HERE, name)
        if os.path.exists(p):
            return p
    return None


def ai_pill(scale=1.0):
    if os.environ.get('SHOW_AI_LABEL') != '1':      # mặc định TẮT nhãn: video người dẫn là người thật
        return Image.new('RGBA', (2, 2))
    try:
        f = ImageFont.truetype(os.path.join(HERE, 'fonts', 'Poppins-Bold.ttf'), int(20 * scale))
    except Exception:
        f = ImageFont.load_default()
    t = 'AI host'
    w = int(f.getlength(t)) + int(20 * scale); h = int(32 * scale)
    im = Image.new('RGBA', (w, h)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=h // 2, fill=(0, 0, 0, 150))
    d.text((int(10 * scale), int(2 * scale)), t, font=f, fill=(255, 255, 255, 235))
    return im


def frame_assets(w, h, radius=26):
    """Trả về (khung nền có bóng + viền, mặt nạ bo góc, nhãn AI) – kích thước khung = (w+24, h+24)."""
    m4 = Image.new('L', (w * 4, h * 4), 0)
    ImageDraw.Draw(m4).rounded_rectangle([0, 0, w * 4 - 1, h * 4 - 1], radius=radius * 4, fill=255)
    mask = m4.resize((w, h), Image.LANCZOS)
    base = Image.new('RGBA', (w + 24, h + 24)); d = ImageDraw.Draw(base)
    d.rounded_rectangle([6, 10, w + 22, h + 24], radius=radius + 6, fill=(0, 0, 0, 110))
    d.rounded_rectangle([0, 0, w + 11, h + 11], radius=radius + 5, fill=ACC + (255,))
    return base, mask, ai_pill(w / 300)


def overlay_on_video(src_video, dst_video, voice, x, y, w, fps=30, workdir='/tmp'):
    """Chồng ô người dẫn (chạy vòng tới–lui) lên video có sẵn. Không có video người dẫn thì chép nguyên."""
    hp = host_path(voice)
    if not hp:
        return False
    h = int(round(w * 354 / 300))
    base, mask, pill = frame_assets(w, h)
    bp, mp, pp = f'{workdir}/host_base.png', f'{workdir}/host_mask.png', f'{workdir}/host_pill.png'
    base.save(bp); mask.save(mp); pill.save(pp)
    loop = f'{workdir}/host_loop.mp4'
    subprocess.check_call(['ffmpeg', '-y', '-loglevel', 'error', '-i', hp, '-an', '-filter_complex',
                           f'[0:v]scale={w}:{h},fps={fps},split[a][b];[b]reverse[r];[a][r]concat=n=2:v=1:a=0,format=yuv420p[v]',
                           '-map', '[v]', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', loop])
    fc = (f'[1:v]format=rgba[hv];[3:v]format=gray,scale={w}:{h}[m];[hv][m]alphamerge[ha];'
          f'[0:v][2:v]overlay={x}:{y}[b1];[b1][ha]overlay={x + 6}:{y + 6}:shortest=1[b2];'
          f'[b2][4:v]overlay={x + 14}:{y + h - pill.height - 2}[v]')
    subprocess.check_call(['ffmpeg', '-y', '-loglevel', 'error', '-i', src_video, '-stream_loop', '-1', '-i', loop,
                           '-i', bp, '-i', mp, '-i', pp, '-filter_complex', fc, '-map', '[v]', '-map', '0:a?',
                           '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-pix_fmt', 'yuv420p',
                           '-c:a', 'copy', '-t', str(_dur(src_video)), dst_video])
    return True


def _dur(p):
    return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                          '-of', 'csv=p=0', p]).decode().strip())
