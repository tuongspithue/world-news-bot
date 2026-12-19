"""Dạo quanh thế giới – video phân tích ~2 phút ("World in Focus").

Nhận kịch bản (JSON) từ Apps Script qua repository_dispatch, rồi:
  ảnh nền từ các bài báo (Ken Burns) + tiêu đề, phụ đề chạy theo lời + emoji chuyển động
  + lời đọc tiếng Anh edge-tts + nhạc nền nhỏ -> MP4 9:16 -> đăng Facebook
  (≤ 89 giây: Reel; dài hơn: video thường) -> bình luận danh sách nguồn.
payload: job, script (chuỗi JSON), page_id, token_secret, music_folder_id, preview, voice, rate
"""
import os, sys, json, math, random, re, subprocess, asyncio, time, io, datetime
import requests
from PIL import Image, ImageDraw, ImageFont, ImageFilter

P = json.loads(os.environ.get('PAYLOAD') or '{}')
S = P.get('script') or {}
if isinstance(S, str):
    S = json.loads(S)
PREVIEW = str(P.get('preview', '')).lower() in ('1', 'true', 'yes')
OFFLINE = os.environ.get('OFFLINE') == '1'          # thử trên máy: không TTS, không tải mạng
W, H, FPS = 1080, 1920, 24
OUT = os.environ.get('OUT_DIR', '/tmp/analysis'); os.makedirs(OUT, exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
FONT = lambda name, size: ImageFont.truetype(os.path.join(HERE, 'fonts', name + '.ttf'), size)
ACC = (255, 210, 63)          # vàng nhấn
ACC2 = (0, 200, 255)          # xanh phụ
INK = (12, 16, 28)
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36'}
VOICE = P.get('voice') or 'en-US-AndrewNeural'
RATE = P.get('rate') or '+0%'
rnd = random.Random(str(P.get('job') or 'x'))


def log(*a):
    print(*a, flush=True)


def dur(path):
    return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                          '-of', 'csv=p=0', path]).decode().strip())


# ───────────────────────── 1) đoạn kịch bản ─────────────────────────
segs = []
hook = S.get('hook') or {}
segs.append({'kind': 'hook', 'say': hook.get('say', ''), 'show': hook.get('show') or S.get('title', ''),
             'emoji': hook.get('emoji') or ['🌍'], 'img': hook.get('img', 0), 'label': 'TODAY\'S BIG STORY'})
for p in S.get('parts') or []:
    segs.append({'kind': 'part', 'say': p.get('say', ''), 'show': p.get('show', ''), 'emoji': p.get('emoji') or [],
                 'img': p.get('img'), 'label': (p.get('label') or '').upper()})
out_ = S.get('outro') or {}
segs.append({'kind': 'outro', 'say': out_.get('say', ''), 'show': out_.get('show', ''),
             'emoji': out_.get('emoji') or ['💬'], 'img': out_.get('img'), 'label': 'YOUR TAKE'})
segs = [s for s in segs if s['say'].strip()]
if len(segs) < 3:
    sys.exit('Kịch bản quá ngắn')
NPART = sum(1 for s in segs if s['kind'] == 'part')


# ───────────────────────── 2) lời đọc + mốc từng từ ─────────────────────────
async def tts(text, path):
    import edge_tts
    words = []
    c = edge_tts.Communicate(text, VOICE, rate=RATE, boundary='WordBoundary')
    with open(path, 'wb') as f:
        async for ch in c.stream():
            if ch['type'] == 'audio':
                f.write(ch['data'])
            elif ch['type'] == 'WordBoundary':
                words.append((ch['offset'] / 1e7, (ch['offset'] + ch['duration']) / 1e7, ch['text']))
    return words


def fake_tts(text, path):
    ws = text.split(); t, words = 0.15, []
    for w in ws:
        d = 0.18 + 0.045 * len(w); words.append((t, t + d, w)); t += d + 0.05
    subprocess.check_call(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=24000:cl=mono',
                           '-t', f'{t + 0.2:.2f}', path])
    return words


sys.path.insert(0, HERE)
import ttsutil
for i, s in enumerate(segs):
    a = f'{OUT}/a{i:02d}.mp3'
    if OFFLINE:
        words = fake_tts(s['say'], a)
    else:
        try:
            words, used = ttsutil.speak(s['say'], VOICE, RATE, a, want_words=True, log=log)
            VOICE = used                               # giữ giọng dự phòng cho các đoạn sau cho đồng nhất
        except Exception as e:
            sys.exit('Không tạo được lời đọc đoạn ' + str(i) + ': ' + str(e))
        time.sleep(0.6)                                # giãn nhẹ giữa các đoạn để không bị dịch vụ chặn
    d = dur(a)
    if not words:                                  # không có mốc từ: chia đều theo độ dài
        ws = s['say'].split(); tot = sum(len(w) + 2 for w in ws); t = 0
        for w in ws:
            dd = d * (len(w) + 2) / tot; words.append((t, t + dd, w)); t += dd
    s.update(audio=a, words=words, dur=d + (0.55 if s['kind'] == 'hook' else 0.3))
TOTAL = sum(s['dur'] for s in segs)
t0 = 0
for s in segs:
    s['t0'] = t0; t0 += s['dur']
log('Tổng thời lượng', round(TOTAL, 1), 's; giọng', VOICE, RATE, '; đoạn', len(segs))


# ───────────────────────── 3) ảnh nền ─────────────────────────
def get_img(url, page=''):
    if OFFLINE and os.path.exists(url):
        return Image.open(url).convert('RGB')
    r = None
    for hd in (dict(UA, Referer=page) if page else UA, UA, {'User-Agent': 'facebookexternalhit/1.1'}):
        try:
            r = requests.get(url, headers=hd, timeout=30)
            if r.ok and len(r.content) > 5000:
                break
        except Exception as e:
            log('ảnh thử lại', e)
    r.raise_for_status()
    im = Image.open(io.BytesIO(r.content)).convert('RGB')
    if im.width < 400 or im.height < 250:
        raise ValueError('ảnh quá nhỏ')
    return im


# Ảnh bài báo: bật mặc định; không có ảnh thì dùng nền tự vẽ
ARTICLE_PHOTOS = os.environ.get('ARTICLE_PHOTOS', '1') != '0'   # mặc định BẬT ảnh bài báo; tắt: ARTICLE_PHOTOS=0
IMGS = []
for it in ((S.get('images') or [])[:8] if ARTICLE_PHOTOS else []):
    try:
        IMGS.append((get_img(it['url'], it.get('page', '')), (it.get('credit') or '').strip()))
    except Exception as e:
        log('Ảnh lỗi', it.get('url'), e)
log('Ảnh nền dùng được:', len(IMGS))


def cover(im, w, h):
    sc = max(w / im.width, h / im.height)
    im = im.resize((max(w, int(im.width * sc + 1)), max(h, int(im.height * sc + 1))), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


BW, BH = int(W * 1.16), int(H * 1.16)


PALETTES = [((10, 22, 60), (24, 110, 170), (0, 200, 255)), ((30, 12, 60), (120, 40, 150), (255, 90, 170)),
            ((8, 28, 48), (20, 120, 110), (60, 230, 170)), ((40, 16, 20), (150, 50, 40), (255, 160, 60)),
            ((14, 18, 44), (60, 60, 160), (140, 160, 255)), ((10, 30, 30), (30, 90, 130), (255, 210, 63))]


def make_bg(idx, emoji=None):
    """Nền tự vẽ (không bản quyền): dải màu chéo + đốm sáng mờ + lưới chấm + emoji lớn mờ làm hình minh hoạ."""
    if IMGS:
        im, credit = IMGS[idx % len(IMGS)]
        blur = cover(im, BW, BH).filter(ImageFilter.GaussianBlur(28))
        blur.paste(cover(im, BW, int(BH * 0.62)), (0, int(BH * 0.06)))
        return blur, credit
    c0, c1, c2 = PALETTES[idx % len(PALETTES)]
    sw, sh = BW // 4, BH // 4                                 # vẽ ở 1/4 kích thước rồi phóng to (nhanh, mịn)
    g = Image.new('RGB', (sw, sh)); px = g.load()
    for y in range(sh):
        for x in range(sw):
            k = min(1, max(0, (x / sw) * 0.35 + (y / sh) * 0.65))
            px[x, y] = tuple(int(c1[j] * (1 - k) + c0[j] * k) for j in range(3))
    glow = Image.new('RGBA', (sw, sh)); gd = ImageDraw.Draw(glow)
    r = random.Random(idx * 7 + 3)
    for _ in range(4):
        cx, cy, rad = r.randint(0, sw), r.randint(0, int(sh * 0.6)), r.randint(sw // 5, sw // 2)
        gd.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=c2 + (70,))
    glow = glow.filter(ImageFilter.GaussianBlur(sw // 10))
    g = g.convert('RGBA'); g.alpha_composite(glow)
    g = g.resize((BW, BH), Image.BICUBIC)
    dots = Image.new('RGBA', (BW, BH)); dd = ImageDraw.Draw(dots)
    for y in range(40, int(BH * 0.62), 46):
        for x in range(30 + (y // 46 % 2) * 23, BW, 46):
            dd.ellipse([x - 2, y - 2, x + 2, y + 2], fill=(255, 255, 255, 26))
    g.alpha_composite(dots)
    if emoji:
        try:
            big = emoji_img(emoji, 560).copy()
            big.putalpha(big.getchannel('A').point(lambda v: int(v * 0.30)))
            g.alpha_composite(big.filter(ImageFilter.GaussianBlur(2)), ((BW - 560) // 2, int(BH * 0.17)))
        except Exception as e:
            log('emoji nền lỗi', e)
    return g.convert('RGB'), ''


# lớp phủ tối dần xuống dưới để chữ dễ đọc
SHADE = Image.new('RGBA', (W, H)); _d = ImageDraw.Draw(SHADE)
for y in range(H):
    k = y / H
    a = int(95 + 70 * max(0, (0.35 - k) / 0.35)) if k < 0.35 else int(95 + 150 * min(1, (k - 0.35) / 0.25))
    _d.line([(0, y), (W, y)], fill=(6, 9, 18, min(a, 235)))


# ───────────────────────── 4) chữ ─────────────────────────
F_TITLE = FONT('Poppins-ExtraBold', 82)
F_HOOK = FONT('Poppins-ExtraBold', 96)
F_SUB = FONT('Poppins-Bold', 50)
F_LABEL = FONT('Poppins-Bold', 34)
F_SMALL = FONT('Poppins-Medium', 28)
F_BRAND = FONT('Poppins-ExtraBold', 34)


_FIX = str.maketrans({'\u2010': '-', '\u2011': '-', '\u2012': '-', '\u2013': '–', '\u2015': '—', '\u00a0': ' ',
                      '\u202f': ' ', '\u2009': ' ', '\u200b': '', '\u2060': ''})


def wrap_rich(text, font, maxw):
    """Tách dòng; *từ* được tô vàng. Trả về [[(từ, nhấn)], ...]."""
    text = str(text).translate(_FIX)
    toks, hl = [], False
    for part in re.split(r'(\*)', text):
        if part == '*':
            hl = not hl; continue
        for w in part.split():
            if toks and re.fullmatch(r'[.,;:!?…)”"\']+', w):
                toks[-1] = (toks[-1][0] + w, toks[-1][1])
            else:
                toks.append((w, hl))
    lines, cur, cw = [], [], 0
    sp = font.getlength(' ')
    for w, h in toks:
        lw = font.getlength(w)
        if cur and cw + sp + lw > maxw:
            lines.append(cur); cur, cw = [], 0
        cw += (sp if cur else 0) + lw; cur.append((w, h))
    if cur:
        lines.append(cur)
    return lines


def text_block(text, font, maxw, align='left', color=(255, 255, 255), shadow=True, lh=1.12):
    lines = wrap_rich(text, font, maxw)
    asc, desc = font.getmetrics(); lhpx = int((asc + desc) * lh)
    img = Image.new('RGBA', (maxw + 20, lhpx * len(lines) + 20)); d = ImageDraw.Draw(img)
    sp = font.getlength(' ')
    for li, ln in enumerate(lines):
        lw = sum(font.getlength(w) for w, _ in ln) + sp * (len(ln) - 1)
        x = 10 + ((maxw - lw) / 2 if align == 'center' else 0); y = 10 + li * lhpx
        for w, h in ln:
            if shadow:
                d.text((x + 4, y + 5), w, font=font, fill=(0, 0, 0, 170))
            d.text((x, y), w, font=font, fill=ACC if h else color)
            x += font.getlength(w) + sp
    return img


def pill(text, font, bg, fg, padx=22, pady=10):
    w = int(font.getlength(text)) + padx * 2; asc, desc = font.getmetrics(); h = asc + desc + pady * 2
    im = Image.new('RGBA', (w, h)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=h // 2, fill=bg)
    d.text((padx, pady - 2), text, font=font, fill=fg)
    return im


# ───────────────────────── 5) emoji ─────────────────────────
_emo_cache = {}


def emoji_img(ch, size):
    key = (ch, size)
    if key in _emo_cache:
        return _emo_cache[key]
    im = None
    cps = [f'{ord(c):x}' for c in ch]
    names = ['-'.join(cps), '-'.join(c for c in cps if c != 'fe0f')]
    if os.environ.get('NO_EMOJI') != '1':
        import cairosvg
        for nm in dict.fromkeys(names):
            for base in ('https://raw.githubusercontent.com/jdecked/twemoji/main/assets/svg/',
                         'https://cdn.jsdelivr.net/gh/jdecked/twemoji@latest/assets/svg/'):
                try:
                    r = requests.get(base + nm + '.svg', timeout=20)
                    if r.ok and b'<svg' in r.content[:300]:
                        png = cairosvg.svg2png(bytestring=r.content, output_width=size, output_height=size)
                        im = Image.open(io.BytesIO(png)).convert('RGBA'); break
                except Exception as e:
                    log('emoji lỗi', ch, e)
            if im:
                break
    if im is None:                                   # dự phòng: vòng tròn màu
        im = Image.new('RGBA', (size, size)); d = ImageDraw.Draw(im)
        d.ellipse([4, 4, size - 4, size - 4], fill=ACC + (235,))
    _emo_cache[key] = im
    return im


def ease_out_back(x):
    c1 = 1.70158; c3 = c1 + 1
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


SLOTS = [(150, 300), (900, 280), (880, 610), (190, 630), (540, 230)]


def plan_emojis(s, si):
    em = [e for e in (s['emoji'] or []) if e][:3]
    spots = SLOTS[:]; rnd.shuffle(spots)
    plan = []
    for k, e in enumerate(em):
        x, y = spots[k]
        size = 210 if s['kind'] == 'hook' else rnd.choice([150, 170, 190])
        plan.append({'e': e, 'x': x, 'y': y, 'size': size, 'delay': 0.25 + 0.55 * k + rnd.random() * 0.2,
                     'fx': rnd.choice(['bob', 'wiggle', 'pulse', 'float']), 'ph': rnd.random() * 6.28})
    return plan


def draw_emojis(frame, plan, t):
    for p in plan:
        lt = t - p['delay']
        if lt < 0:
            continue
        pop = ease_out_back(min(1, lt / 0.45))
        sc, ang, dx, dy = pop, 0, 0, 0
        w = lt * 2 * math.pi
        if p['fx'] == 'bob':
            dy = 18 * math.sin(w * 0.9 + p['ph'])
        elif p['fx'] == 'wiggle':
            ang = 12 * math.sin(w * 1.4 + p['ph'])
        elif p['fx'] == 'pulse':
            sc *= 1 + 0.08 * math.sin(w * 1.6 + p['ph'])
        else:
            dy = -12 * lt; dx = 10 * math.sin(w * 0.6 + p['ph'])
        size = max(8, int(p['size'] * sc))
        im = emoji_img(p['e'], p['size'])
        im = im.resize((size, size), Image.BILINEAR)
        if ang:
            im = im.rotate(ang, resample=Image.BILINEAR, expand=True)
        frame.alpha_composite(im, (int(p['x'] + dx - im.width / 2), int(p['y'] + dy - im.height / 2)))



# ───────────────────────── 5b) người dẫn ở góc: ảnh thầy (đầu → giữa ngực-bụng), miệng mấp máy khi có lời ─────────────────────────
HOST = None
CW = 300                                   # bề ngang ô người dẫn trên video
try:
    import numpy as np, cv2
    _hp = os.path.join(HERE, 'host.jpg')
    if os.path.exists(_hp) and str(P.get('host', '1')) != '0':
        _src = np.array(Image.open(_hp).convert('RGB'))
        _H, _W = _src.shape[:2]
        _MX, _MY = 424.0, 510.0                    # khe giữa hai môi trong host.jpg (1220×1440, ảnh đã lật ngang)
        _yy, _xx = np.mgrid[0:_H, 0:_W].astype(np.float32)
        _hw = np.clip(62 + (_yy - _MY) * 0.9, 62, 160)
        _wx = np.clip(1 - ((_xx - _MX) / _hw) ** 2, 0, 1)
        _wy = np.where(_yy < _MY, 0, np.clip(1 - (_yy - _MY) / 190.0, 0, 1))
        _ramp = np.clip((_yy - _MY + 2) / 6.0, 0, 1)
        _base = (_wx * _wy * _ramp).astype(np.float32)
        CH = int(CW * _H / _W)
        _m4 = Image.new('L', (CW * 4, CH * 4), 0)
        ImageDraw.Draw(_m4).rounded_rectangle([0, 0, CW * 4 - 1, CH * 4 - 1], radius=26 * 4, fill=255)
        _mask = _m4.resize((CW, CH), Image.LANCZOS)
        HOST = []
        for lv in range(7):
            o = lv / 6; d = o * 20.0
            out = cv2.remap(_src, _xx, _yy - d * _base, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
            pil = Image.fromarray(out)
            if d > 1:
                m = Image.new('L', (_W, _H), 0)
                w = 30 + 8 * o
                ImageDraw.Draw(m).ellipse([_MX - w, _MY - 1, _MX + w, _MY + d], fill=200)
                pil = Image.composite(Image.new('RGB', (_W, _H), (70, 30, 32)), pil, m.filter(ImageFilter.GaussianBlur(3)))
            card = pil.resize((CW, CH), Image.LANCZOS).convert('RGBA'); card.putalpha(_mask)
            tile = Image.new('RGBA', (CW + 24, CH + 24))
            dd = ImageDraw.Draw(tile)
            dd.rounded_rectangle([6, 10, CW + 22, CH + 24], radius=32, fill=(0, 0, 0, 110))      # bóng
            dd.rounded_rectangle([0, 0, CW + 11, CH + 11], radius=31, fill=ACC + (255,))         # viền vàng
            tile.alpha_composite(card, (6, 6))
            HOST.append(tile)
        log('Đã dựng ô người dẫn', CW, 'x', CH)
except Exception as e:
    log('Không dựng được người dẫn:', e); HOST = None


# Ưu tiên đoạn video người dẫn (reel/host.mp4, đã cắt + lật): chạy vòng tới–lui suốt video
HOST_VID = None
try:
    sys.path.insert(0, HERE)
    import hostcard
    _hv = hostcard.host_path(VOICE) or ''
    if os.path.exists(_hv) and str(P.get('host', '1')) != '0':
        _w, _h = 300, 354
        raw = subprocess.check_output(['ffmpeg', '-loglevel', 'error', '-i', _hv, '-an', '-vf', f'scale={_w}:{_h},fps={FPS}',
                                       '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'])
        n = len(raw) // (_w * _h * 3)
        _base, _mask, _pill = hostcard.frame_assets(_w, _h)
        HOST_VID = []
        for k in range(n):
            fr = Image.frombytes('RGB', (_w, _h), raw[k * _w * _h * 3:(k + 1) * _w * _h * 3]).convert('RGBA')
            fr.putalpha(_mask)
            t_ = _base.copy(); t_.alpha_composite(fr, (6, 6)); t_.alpha_composite(_pill, (14, 6 + _h - _pill.height - 8)); HOST_VID.append(t_)
        if len(HOST_VID) > 2:
            HOST_VID = HOST_VID + HOST_VID[-2:0:-1]          # tới rồi lui cho liền mạch
        log('Đã nạp video người dẫn:', os.path.basename(_hv), n, 'khung')
except Exception as e:
    log('Không nạp được video người dẫn:', e); HOST_VID = None


def mouth_level(s, lt, prev):
    """Độ mở miệng 0..1: chỉ mấp máy khi đang có lời (theo mốc từng từ), không khớp khẩu hình."""
    la = lt - (0.35 if s['kind'] == 'hook' else 0.12)
    talking = any(w[0] - 0.03 <= la <= w[1] + 0.03 for w in s['words'])
    if talking:
        tgt = 0.25 + 0.75 * abs(math.sin(2 * math.pi * 3.7 * la + 1.3 * math.sin(2 * math.pi * 1.1 * la)))
    else:
        tgt = 0.0
    return prev * 0.45 + tgt * 0.55

# ───────────────────────── 6) dựng sẵn lớp tĩnh của từng đoạn ─────────────────────────
TOPIC = (S.get('topic') or '').upper()[:42]
DATE = datetime.datetime.utcnow() + datetime.timedelta(hours=7)
BRAND = pill('WORLD IN FOCUS', F_BRAND, ACC + (255,), INK)
DATE_PILL = pill(DATE.strftime('%d %b %Y').upper(), F_SMALL, (255, 255, 255, 40), (255, 255, 255, 235))

pidx = 0
for si, s in enumerate(segs):
    bg, credit = make_bg(s['img'] if (IMGS and isinstance(s['img'], int)) else si, (s['emoji'] or ['🌍'])[0])
    s['bg'] = bg
    s['zoom_in'] = si % 2 == 0
    s['pan'] = rnd.choice([-1, 1])
    st = Image.new('RGBA', (W, H))
    st.alpha_composite(SHADE)
    st.alpha_composite(BRAND, (54, 74))
    st.alpha_composite(DATE_PILL, (W - 54 - DATE_PILL.width, 80))
    if TOPIC and s['kind'] != 'hook':
        st.alpha_composite(text_block(TOPIC, F_SMALL, 960, color=(220, 228, 240), shadow=False), (44, 150))
    if credit:
        st.alpha_composite(text_block('Photo: ' + credit[:40], F_SMALL, 700, color=(200, 205, 215), shadow=False),
                           (44, H - 96))
    if s['kind'] == 'part':
        pidx += 1
        lab = pill(f'{pidx}/{NPART}  ' + (s['label'] or 'KEY POINT')[:28], F_LABEL, ACC2 + (255,), INK)
        s['label_img'] = lab
        s['title_img'] = text_block(s['show'], F_TITLE, 960)
        s['title_y'] = 900
    elif s['kind'] == 'hook':
        s['label_img'] = pill(s['label'], F_LABEL, (255, 80, 80, 255), (255, 255, 255))
        s['title_img'] = text_block(s['show'], F_HOOK, 960, align='center')
        s['title_y'] = 760
    else:
        s['label_img'] = pill(s['label'], F_LABEL, ACC + (255,), INK)
        s['title_img'] = text_block(s['show'], F_TITLE, 960, align='center')
        s['title_y'] = 820
        st.alpha_composite(text_block('Sources in the first comment  ·  Follow for a daily world briefing',
                                      F_SMALL, 960, align='center', color=(230, 235, 245)), (50, 1330))
    s['static'] = st
    s['emo'] = plan_emojis(s, si)
    # phụ đề: nhóm 3–5 từ theo mốc thời gian lời đọc
    grp, cur = [], []
    for w in s['words']:
        cur.append(w)
        if len(cur) >= 5 or (len(cur) >= 3 and re.search(r'[.,;:!?]$', w[2])):
            grp.append(cur); cur = []
    if cur:
        grp.append(cur)
    s['subs'] = grp
    s['subcache'] = {}
log('Đã dựng lớp tĩnh')


def sub_img(s, gi, wi):
    key = (gi, wi)
    if key in s['subcache']:
        return s['subcache'][key]
    grp = s['subs'][gi]
    text = ' '.join(('*' + w[2] + '*') if k == wi else w[2] for k, w in enumerate(grp))
    tb = text_block(text, F_SUB, 940, align='center', shadow=False)
    box = Image.new('RGBA', (tb.width + 40, tb.height + 16)); d = ImageDraw.Draw(box)
    d.rounded_rectangle([0, 0, box.width - 1, box.height - 1], radius=26, fill=(0, 0, 0, 165))
    box.alpha_composite(tb, (20, 8))
    s['subcache'][key] = box
    return box


# ───────────────────────── 7) dựng khung hình ─────────────────────────
vid = f'{OUT}/video.mp4'
enc = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                        '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21',
                        '-pix_fmt', 'yuv420p', vid], stdin=subprocess.PIPE)
NF = int(TOTAL * FPS)
si = 0
t_start = time.time()
thumb = None
mo = 0.0
for fi in range(NF):
    t = fi / FPS
    while si < len(segs) - 1 and t >= segs[si + 1]['t0']:
        si += 1
    s = segs[si]; lt = t - s['t0']; k = min(1, lt / s['dur'])
    z = 1.0 + 0.14 * (k if s['zoom_in'] else 1 - k)
    cw, ch = int(BW / z), int(BH / z)
    cx = (BW - cw) / 2 + s['pan'] * (BW - cw) / 2 * (k - 0.5)
    cy = (BH - ch) / 2
    frame = s['bg'].crop((int(cx), int(cy), int(cx) + cw, int(cy) + ch)).resize((W, H), Image.BILINEAR).convert('RGBA')
    frame.alpha_composite(s['static'])
    # nhãn + tiêu đề: trượt lên, hiện dần
    a = min(1, lt / 0.4); off = int(60 * (1 - ease_out_back(a))) if a < 1 else 0
    lab, ti = s['label_img'], s['title_img']
    ly = s['title_y'] - lab.height - 22
    lx = (W - lab.width) // 2 if s['kind'] != 'part' else 54
    tx = (W - ti.width) // 2 if s['kind'] != 'part' else 44
    if a < 1:
        lab = lab.copy(); lab.putalpha(lab.getchannel('A').point(lambda v: int(v * a)))
        ti = ti.copy(); ti.putalpha(ti.getchannel('A').point(lambda v: int(v * a)))
    frame.alpha_composite(lab, (lx, ly + off))
    frame.alpha_composite(ti, (tx, s['title_y'] + off))
    draw_emojis(frame, s['emo'], lt)
    # phụ đề theo từ đang đọc
    if s['kind'] != 'outro':
        for gi, grp in enumerate(s['subs']):
            if grp[0][0] - 0.05 <= lt <= (s['subs'][gi + 1][0][0] if gi + 1 < len(s['subs']) else s['dur']):
                wi = 0
                for k2, w in enumerate(grp):
                    if lt >= w[0]:
                        wi = k2
                b = sub_img(s, gi, wi)
                frame.alpha_composite(b, ((W - b.width) // 2, 1440 - b.height // 2))
                break
    if HOST_VID:
        _ht = HOST_VID[fi % len(HOST_VID)]
        frame.alpha_composite(_ht, (W - 36 - _ht.width, H - 34 - _ht.height))
    elif HOST:
        mo = mouth_level(s, lt, mo)
        _ht = HOST[min(6, int(round(mo * 6)))]
        frame.alpha_composite(_ht, (W - 36 - _ht.width, H - 34 - _ht.height))
    # thanh tiến độ
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle([54, 40, W - 54, 48], radius=4, fill=(255, 255, 255, 70))
    d.rounded_rectangle([54, 40, 54 + int((W - 108) * t / TOTAL), 48], radius=4, fill=ACC + (255,))
    rgb = frame.convert('RGB')
    if s['kind'] == 'hook' and thumb is None and lt > 1.6:
        thumb = rgb.copy(); thumb.save(f'{OUT}/thumb.jpg', quality=90)
    enc.stdin.write(rgb.tobytes())
    if fi % (FPS * 15) == 0:
        log(f'  khung {fi}/{NF} ({time.time() - t_start:.0f}s)')
enc.stdin.close(); enc.wait()
if enc.returncode:
    sys.exit('ffmpeg dựng hình lỗi')
log('Dựng hình xong', round(time.time() - t_start), 's')

# ───────────────────────── 8) âm thanh ─────────────────────────
music, tracks = None, []
if P.get('music_folder_id') and not OFFLINE:
    import musicmix
    for n, fid in enumerate(musicmix.safe_ids(P['music_folder_id'], str(P.get('job')), 2)[:4]):
        for u in (f'https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t',
                  f'https://drive.google.com/uc?export=download&id={fid}&confirm=t'):
            try:
                r = requests.get(u, timeout=120)
                if r.ok and len(r.content) > 50000 and not r.content[:20].lstrip().lower().startswith((b'<!doctype', b'<html')):
                    tp = f'{OUT}/music{n}.mp3'; open(tp, 'wb').write(r.content); tracks.append(tp); break
            except Exception as e:
                log('Nhạc lỗi', e)
if OFFLINE and os.environ.get('TEST_MUSIC'):
    tracks = os.environ['TEST_MUSIC'].split(',')
if tracks:
    try:
        import musicmix
        music = musicmix.build(tracks, TOTAL, f'{OUT}/bgmix.wav', OUT, seed=str(P.get('job') or 'x'), log=log)
    except Exception as e:
        log('Ghép nhạc lỗi', e)
    if not music:
        music = tracks[0]
cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-i', vid]
filt, labels = [], []
for i, s in enumerate(segs):
    cmd += ['-i', s['audio']]
    ms = int((s['t0'] + (0.35 if s['kind'] == 'hook' else 0.12)) * 1000)
    filt.append(f'[{i + 1}:a]aresample=44100,adelay={ms}|{ms},volume=1.5[v{i}]'); labels.append(f'[v{i}]')
if music:
    mi = len(segs) + 1
    cmd += ['-stream_loop', '-1', '-i', music]
    filt.append(f'[{mi}:a]aresample=44100,volume=0.10,atrim=0:{TOTAL:.2f},afade=t=out:st={TOTAL - 2.5:.2f}:d=2.5[bg]')
    labels.append('[bg]')
filt.append(''.join(labels) + f'amix=inputs={len(labels)}:duration=longest:normalize=0,atrim=0:{TOTAL:.2f}[aout]')
final = f'{OUT}/final.mp4'
cmd += ['-filter_complex', ';'.join(filt), '-map', '0:v', '-map', '[aout]', '-c:v', 'copy', '-c:a', 'aac',
        '-b:a', '160k', '-movflags', '+faststart', final]
subprocess.check_call(cmd)
log('Video:', final, round(dur(final), 1), 's', os.path.getsize(final) // 1024, 'KB')

if PREVIEW or OFFLINE:
    # ảnh ghép 6 khung để xem nhanh
    shots = []
    for k in range(6):
        tt = TOTAL * (0.03 + 0.94 * k / 5)
        fp = f'{OUT}/shot{k}.png'
        subprocess.call(['ffmpeg', '-y', '-loglevel', 'error', '-ss', f'{tt:.2f}', '-i', final, '-frames:v', '1', '-vf', 'scale=360:-1', fp])
        if os.path.exists(fp):
            shots.append(Image.open(fp).convert('RGB'))
    if shots:
        sheet = Image.new('RGB', (360 * len(shots), shots[0].height))
        for k, im in enumerate(shots):
            sheet.paste(im, (360 * k, 0))
        sheet.save(f'{OUT}/sheet.jpg', quality=85)
    log('Chế độ xem trước: không đăng.')
    sys.exit(0)

# ───────────────────────── 9) đăng Facebook ─────────────────────────
PAGE_ID = str(P['page_id']); TOKEN = os.environ.get(P.get('token_secret') or '', '')
if not TOKEN:
    sys.exit('Không có token Trang')
GV = 'https://graph.facebook.com/v23.0'
def full_text():
    """Tiêu đề + toàn văn bài phân tích (theo từng phần) + hashtag."""
    tags = ' '.join(re.findall(r'#\w+', S.get('caption', '')))
    intro = re.sub(r'\s*#\w+', '', S.get('caption', '')).strip()
    out = [S.get('title', '').strip(), '']
    if hook.get('say'):
        out += [hook['say'].strip(), '']
    for p in S.get('parts') or []:
        if p.get('say'):
            out += ['▶ ' + (p.get('label') or 'Key point').upper(), p['say'].strip(), '']
    if out_.get('say'):
        out += ['💬 ' + out_['say'].strip(), '']
    if intro:
        out += [intro, '']
    out.append(tags or '#WorldNews #WorldInFocus')
    return '\n'.join(out).strip().translate(_FIX)


cap = full_text()[:5000]
length = dur(final)
post_id = vid_id = None
if length <= 89:
    r = requests.post(f'{GV}/{PAGE_ID}/video_reels', data={'upload_phase': 'start', 'access_token': TOKEN}, timeout=60)
    r.raise_for_status(); vid_id, up = r.json()['video_id'], r.json()['upload_url']
    with open(final, 'rb') as fh:
        u = requests.post(up, headers={'Authorization': 'OAuth ' + TOKEN, 'offset': '0',
                                       'file_size': str(os.path.getsize(final))}, data=fh, timeout=600)
    u.raise_for_status()
    f = requests.post(f'{GV}/{PAGE_ID}/video_reels', data={'upload_phase': 'finish', 'video_id': vid_id,
                      'access_token': TOKEN, 'video_state': 'PUBLISHED', 'description': cap}, timeout=120)
    log(f.status_code, f.text[:300]); f.raise_for_status(); post_id = f.json().get('post_id')
else:
    files = {'source': open(final, 'rb')}
    if thumb is not None:
        files['thumb'] = open(f'{OUT}/thumb.jpg', 'rb')
    f = requests.post(f'https://graph-video.facebook.com/v23.0/{PAGE_ID}/videos', files=files,
                      data={'access_token': TOKEN, 'title': S.get('title', '')[:250], 'description': cap,
                            'published': 'true'}, timeout=900)
    log(f.status_code, f.text[:300]); f.raise_for_status(); vid_id = f.json().get('id')
for _ in range(18):
    st = requests.get(f'{GV}/{vid_id}', params={'fields': 'status,permalink_url', 'access_token': TOKEN}, timeout=30).json()
    log(st)
    if (st.get('status') or {}).get('video_status') in ('ready', 'error'):
        break
    time.sleep(10)

# nguồn ở bình luận đầu tiên
src = [x for x in (S.get('sources') or []) if x.get('url')][:8]
if src:
    msg = '📚 Sources:\n' + '\n'.join(f"• {x.get('name') or 'Source'}: {x['url']}" for x in src)
    for target in dict.fromkeys([post_id, f'{PAGE_ID}_{vid_id}', vid_id]):
        if not target:
            continue
        cm = requests.post(f'{GV}/{target}/comments', data={'message': msg, 'access_token': TOKEN}, timeout=60)
        log('Bình luận', target, cm.status_code, cm.text[:200])
        if cm.ok:
            break

# đăng cùng video lên YouTube
try:
    sys.path.insert(0, HERE)
    import youtube
    tags = [t.lstrip('#') for t in re.findall(r'#\w+', S.get('caption', ''))] + ['world news', 'analysis', 'World in Focus']
    srcs = '\n'.join(f"• {x.get('name') or 'Source'}: {x['url']}" for x in src)
    youtube.upload(final, S.get('title', 'World in Focus'), (full_text() + '\n\nSources:\n' + srcs).strip(), tags)
except Exception as e:
    log('YouTube bỏ qua:', e)
