"""Dạo quanh thế giới – BẢN TIN THẾ GIỚI dạng video (sáng / tối, đổi theme).

Cấu trúc: mở đầu (danh sách các tin, hiện lần lượt) → mỗi tin 20–30 s tóm tắt (ảnh của tin, tiêu đề,
lời đọc tiếng Anh + DÒNG PHỤ ĐỀ tiếng Anh chạy theo từng từ) → kết.
Trang trí: hạt sáng (sáng) / sao lấp lánh (tối), khung góc, vệt sáng lướt qua tiêu đề, chấm LIVE nhấp nháy,
dải chữ chạy các tít ở chân video, emoji chuyển động, ô người dẫn góc trên bên phải.
payload: job, script (chuỗi JSON), page_id, token_secret, music_folder_id, kind (reel|story), voice, rate, preview
script: {edition, date, intro, outro, stories:[{headline, say, tag, emoji[], image, page, source}], caption, links, title}
kind=story → bản ngắn (mở đầu + kết) đăng lên Tin.
"""
import os, sys, json, math, random, re, subprocess, time, io, datetime
import requests
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops

P = json.loads(os.environ.get('PAYLOAD') or '{}')
S = P.get('script') or {}
if isinstance(S, str):
    S = json.loads(S)
PREVIEW = str(P.get('preview', '')).lower() in ('1', 'true', 'yes')
OFFLINE = os.environ.get('OFFLINE') == '1'
KIND = (P.get('kind') or 'reel').lower()
SHORT = KIND == 'story' or bool(S.get('short'))
W, H, FPS = 1080, 1920, 24
OUT = os.environ.get('OUT_DIR', '/tmp/bulletin'); os.makedirs(OUT, exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
FONT = lambda name, size: ImageFont.truetype(os.path.join(HERE, 'fonts', name + '.ttf'), size)
INK = (12, 16, 28)
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36'}
VOICE = P.get('voice') or 'en-US-AriaNeural'
RATE = P.get('rate') or '+0%'
rnd = random.Random(str(P.get('job') or 'x'))
NOW = datetime.datetime.utcnow() + datetime.timedelta(hours=7)


def log(*a):
    print(*a, flush=True)


def dur(path):
    return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                          '-of', 'csv=p=0', path]).decode().strip())


# ───────────────────────── theme theo buổi ─────────────────────────
ED = (S.get('edition') or ('morning' if NOW.hour < 11 else 'noon' if NOW.hour < 16 else 'evening')).lower()
THEMES = {
    'morning': dict(name='MORNING BRIEFING', badge='☀️', acc=(255, 190, 70), acc2=(255, 112, 90), tint=(40, 18, 6),
                    pal=[((60, 26, 10), (220, 120, 50), (255, 200, 90)), ((40, 20, 40), (230, 110, 90), (255, 220, 120)),
                         ((20, 40, 70), (240, 150, 80), (255, 230, 150))],
                    fx='bokeh', greet='Good morning'),
    'noon': dict(name='MIDDAY BRIEFING', badge='🌤️', acc=(255, 214, 64), acc2=(0, 190, 170), tint=(4, 24, 30),
                 pal=[((6, 40, 50), (20, 140, 150), (255, 220, 90)), ((10, 30, 60), (30, 120, 190), (120, 230, 200))],
                 fx='bokeh', greet='Hello'),
    'evening': dict(name='EVENING BRIEFING', badge='🌙', acc=(110, 215, 255), acc2=(190, 120, 255), tint=(6, 8, 30),
                    pal=[((8, 10, 40), (40, 40, 120), (110, 200, 255)), ((20, 8, 44), (90, 40, 140), (190, 130, 255)),
                         ((4, 18, 40), (20, 70, 120), (90, 230, 255))],
                    fx='stars', greet='Good evening'),
}
TH = THEMES.get(ED, THEMES['evening'])
ACC, ACC2 = TH['acc'], TH['acc2']
# biến thể nhỏ theo ngày trong tuần để không lặp lại hoàn toàn
VAR = NOW.weekday() % 3

# ───────────────────────── 1) đoạn kịch bản ─────────────────────────
stories = [s for s in (S.get('stories') or []) if str(s.get('say', '')).strip() and str(s.get('headline', '')).strip()]
if len(stories) < 2:
    sys.exit('Bản tin quá ít tin')
N = len(stories)
segs = [{'kind': 'intro', 'say': S.get('intro') or f"{TH['greet']}! Here are the top {N} world stories right now.",
         'emoji': [TH['badge'], '🌍'], 'img': 0}]
if not SHORT:
    for i, st in enumerate(stories):
        segs.append({'kind': 'story', 'i': i, 'say': st['say'], 'show': st['headline'], 'emoji': (st.get('emoji') or [])[:2],
                     'img': i, 'tag': str(st.get('tag') or 'WORLD').upper()[:14], 'source': st.get('source') or ''})
segs.append({'kind': 'outro', 'say': S.get('outro') or ("That's your briefing. Follow the page for the next one!" if not SHORT
             else 'Watch the full bulletin on our page. Follow for daily world news!'), 'emoji': ['💬', '👍'], 'img': 0})


# ───────────────────────── 2) lời đọc + mốc từng từ ─────────────────────────
def fake_tts(text, path):
    ws = text.split(); t, words = 0.15, []
    for w in ws:
        d = 0.16 + 0.04 * len(w); words.append((t, t + d, w)); t += d + 0.05
    subprocess.check_call(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=24000:cl=mono',
                           '-t', f'{t + 0.2:.2f}', path])
    return words


import ttsutil
for i, s in enumerate(segs):
    a = f'{OUT}/a{i:02d}.mp3'
    if OFFLINE:
        words = fake_tts(s['say'], a)
    else:
        try:
            words, used = ttsutil.speak(s['say'], VOICE, RATE, a, want_words=True, log=log); VOICE = used
        except Exception as e:
            sys.exit('Không tạo được lời đọc đoạn ' + str(i) + ': ' + str(e))
        time.sleep(0.6)
    d = dur(a)
    if not words:
        ws = s['say'].split(); tot = sum(len(w) + 2 for w in ws); t = 0
        for w in ws:
            dd = d * (len(w) + 2) / tot; words.append((t, t + dd, w)); t += dd
    lead = 0.5 if s['kind'] == 'intro' else 0.35
    extra = 0.6
    if s['kind'] == 'intro':                     # đủ thời gian cho danh sách hiện hết
        extra = max(0.6, 1.4 + 0.75 * N - d)
    s.update(audio=a, words=words, lead=lead, dur=lead + d + extra)
TOTAL = sum(s['dur'] for s in segs)
t0 = 0
for s in segs:
    s['t0'] = t0; t0 += s['dur']
log('Tổng thời lượng', round(TOTAL, 1), 's; giọng', VOICE, RATE, '; đoạn', len(segs), '; theme', ED)


# ───────────────────────── 3) ảnh ─────────────────────────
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


ARTICLE_PHOTOS = os.environ.get('ARTICLE_PHOTOS', '1') != '0'
IMGS = {}
if ARTICLE_PHOTOS:
    for i, st in enumerate(stories):
        if st.get('image'):
            try:
                IMGS[i] = get_img(st['image'], st.get('page', ''))
            except Exception as e:
                log('Ảnh lỗi', st.get('image'), e)
log('Ảnh dùng được:', len(IMGS), '/', N)


def cover(im, w, h):
    sc = max(w / im.width, h / im.height)
    im = im.resize((max(w, int(im.width * sc + 1)), max(h, int(im.height * sc + 1))), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


BW, BH = int(W * 1.14), int(H * 1.14)

# ───────────────────────── 4) emoji (Twemoji) ─────────────────────────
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
    if im is None:
        im = Image.new('RGBA', (size, size)); d = ImageDraw.Draw(im)
        d.ellipse([4, 4, size - 4, size - 4], fill=ACC + (235,))
    _emo_cache[key] = im
    return im


def make_bg(idx, emoji=None, use_img=True):
    if use_img and idx in IMGS:
        im = IMGS[idx]
        blur = cover(im, BW, BH).filter(ImageFilter.GaussianBlur(30))
        blur.paste(cover(im, BW, int(BH * 0.58)), (0, int(BH * 0.08)))
        return blur
    c0, c1, c2 = TH['pal'][idx % len(TH['pal'])]
    sw, sh = BW // 4, BH // 4
    g = Image.new('RGB', (sw, sh)); px = g.load()
    for y in range(sh):
        for x in range(sw):
            k = min(1, max(0, (x / sw) * 0.3 + (y / sh) * 0.7))
            px[x, y] = tuple(int(c1[j] * (1 - k) + c0[j] * k) for j in range(3))
    glow = Image.new('RGBA', (sw, sh)); gd = ImageDraw.Draw(glow)
    r = random.Random(idx * 11 + 5)
    for _ in range(5):
        cx, cy, rad = r.randint(0, sw), r.randint(0, int(sh * 0.7)), r.randint(sw // 6, sw // 2)
        gd.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=c2 + (60,))
    glow = glow.filter(ImageFilter.GaussianBlur(sw // 10))
    g = g.convert('RGBA'); g.alpha_composite(glow)
    g = g.resize((BW, BH), Image.BICUBIC)
    if emoji:
        try:
            big = emoji_img(emoji, 520).copy()
            big.putalpha(big.getchannel('A').point(lambda v: int(v * 0.25)))
            g.alpha_composite(big, ((BW - 520) // 2, int(BH * 0.16)))
        except Exception as e:
            log('emoji nền lỗi', e)
    return g.convert('RGB')


SHADE = Image.new('RGBA', (W, H)); _d = ImageDraw.Draw(SHADE)
tr, tg, tb = TH['tint']
for y in range(H):
    k = y / H
    a = int(90 + 70 * max(0, (0.3 - k) / 0.3)) if k < 0.38 else int(90 + 150 * min(1, (k - 0.38) / 0.22))
    _d.line([(0, y), (W, y)], fill=(tr, tg, tb, min(a, 236)))

# ───────────────────────── 5) chữ ─────────────────────────
F_TITLE = FONT('Poppins-ExtraBold', 74)
F_BIG = FONT('Poppins-ExtraBold', 92)
F_LIST = FONT('Poppins-SemiBold', 40)
F_NUM = FONT('Poppins-ExtraBold', 38)
F_SUB = FONT('Poppins-Bold', 48)
F_LABEL = FONT('Poppins-Bold', 34)
F_SMALL = FONT('Poppins-Medium', 28)
F_BRAND = FONT('BeVietnamPro-ExtraBold', 32)
F_TICK = FONT('Poppins-SemiBold', 32)

_FIX = str.maketrans({'\u2010': '-', '\u2011': '-', '\u2012': '-', '\u2013': '–', '\u2015': '—', '\u00a0': ' ',
                      '\u202f': ' ', '\u2009': ' ', '\u200b': '', '\u2060': ''})


def wrap_rich(text, font, maxw):
    text = str(text).translate(_FIX)
    toks, hl = [], False
    for part in re.split(r'(\*)', text):
        if part == '*':
            hl = not hl; continue
        for w in part.split():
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


def text_block(text, font, maxw, align='left', color=(255, 255, 255), shadow=True, lh=1.12, maxlines=None):
    lines = wrap_rich(text, font, maxw)
    if maxlines and len(lines) > maxlines:
        lines = lines[:maxlines]; lines[-1] = lines[-1][:-1] + [(lines[-1][-1][0].rstrip('.,;:') + '…', lines[-1][-1][1])] if len(lines[-1]) > 1 else lines[-1]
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


def fade(im, a):
    if a >= 1:
        return im
    im = im.copy(); im.putalpha(im.getchannel('A').point(lambda v: int(v * a)))
    return im


def ease_out_back(x):
    c1 = 1.70158; c3 = c1 + 1
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


# ───────────────────────── 6) trang trí ─────────────────────────
def frame_corners():
    im = Image.new('RGBA', (W, H)); d = ImageDraw.Draw(im)
    L, t, m = 70, 6, 26
    col = ACC + (210,)
    for (x, y, sx, sy) in ((m, m, 1, 1), (W - m, m, -1, 1), (m, H - m, 1, -1), (W - m, H - m, -1, -1)):
        d.line([(x, y), (x + sx * L, y)], fill=col, width=t)
        d.line([(x, y), (x, y + sy * L)], fill=col, width=t)
    if VAR == 1:                                  # biến thể: dải sọc chéo mảnh ở đầu
        for k in range(-H, W, 38):
            d.line([(k, 0), (k + 120, 120)], fill=ACC + (22,), width=8)
    elif VAR == 2:                                # biến thể: đường kẻ ngang mảnh
        for y in range(200, 520, 64):
            d.line([(60, y), (W - 60, y)], fill=(255, 255, 255, 14), width=2)
    return im


CORNERS = frame_corners()

# hạt trang trí
PARTS = []
for k in range(46 if TH['fx'] == 'stars' else 30):
    PARTS.append(dict(x=rnd.uniform(0, W), y=rnd.uniform(0, H * (0.72 if TH['fx'] == 'stars' else 1.0)),
                      r=rnd.uniform(2, 5) if TH['fx'] == 'stars' else rnd.uniform(8, 26),
                      sp=rnd.uniform(0.6, 1.6), ph=rnd.uniform(0, 6.28), vy=rnd.uniform(14, 40)))


def draw_particles(layer, t):
    d = ImageDraw.Draw(layer)
    for p in PARTS:
        if TH['fx'] == 'stars':
            a = int(60 + 170 * (0.5 + 0.5 * math.sin(t * 2.4 * p['sp'] + p['ph'])))
            x, y, r = p['x'], p['y'], p['r']
            d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, a))
            if p['r'] > 4.2:                     # sao lớn có tia
                d.line([(x - 3 * r, y), (x + 3 * r, y)], fill=(255, 255, 255, a // 3), width=2)
                d.line([(x, y - 3 * r), (x, y + 3 * r)], fill=(255, 255, 255, a // 3), width=2)
        else:
            y = (p['y'] - p['vy'] * t) % (H + 60) - 30
            x = p['x'] + 18 * math.sin(t * 0.7 * p['sp'] + p['ph'])
            a = int(26 + 30 * (0.5 + 0.5 * math.sin(t * 1.3 * p['sp'] + p['ph'])))
            r = p['r']
            d.ellipse([x - r, y - r, x + r, y + r], fill=ACC + (a,))


# dải chữ chạy ở chân video
TICK_TXT = '   •   '.join(st['headline'] for st in stories) + '   •   '
_tw = int(F_TICK.getlength(TICK_TXT)) + 10
TICK = Image.new('RGBA', (_tw * 2, 56))
_td = ImageDraw.Draw(TICK)
for k in range(2):
    _td.text((k * _tw, 8), TICK_TXT.translate(_FIX), font=F_TICK, fill=(255, 255, 255, 235))
TICK_LABEL = pill('WORLD NEWS', F_LABEL, ACC2 + (255,), (255, 255, 255), padx=18, pady=6)
TICK_Y = H - 96


def draw_ticker(frame, t):
    d = ImageDraw.Draw(frame)
    d.rectangle([0, TICK_Y, W, TICK_Y + 64], fill=(0, 0, 0, 175))
    d.rectangle([0, TICK_Y, W, TICK_Y + 3], fill=ACC + (255,))
    off = int(t * 120) % _tw
    lx = TICK_LABEL.width + 34
    strip = TICK.crop((off, 0, off + W - lx, 56))
    frame.alpha_composite(strip, (lx, TICK_Y + 6))
    frame.alpha_composite(TICK_LABEL, (16, TICK_Y + 6))


def sweep(img, k):
    """Vệt sáng chéo lướt qua chữ (k: 0→1)."""
    if k <= 0 or k >= 1:
        return img
    w, h = img.size
    band = Image.new('L', (w, h), 0); bd = ImageDraw.Draw(band)
    cx = -200 + (w + 400) * k
    for j in range(-60, 61, 6):
        a = int(150 * (1 - abs(j) / 60))
        bd.polygon([(cx + j, 0), (cx + j + 6, 0), (cx + j + 6 - h * 0.4, h), (cx + j - h * 0.4, h)], fill=a)
    band = ImageChops.multiply(band, img.getchannel('A'))
    out = img.copy()
    out.alpha_composite(Image.merge('RGBA', (Image.new('L', (w, h), 255),) * 3 + (band,)))
    return out


SLOTS = [(170, 440), (930, 660), (560, 430), (180, 700), (760, 580)]


def plan_emojis(s):
    if s['kind'] == 'intro':
        return []
    em = [e for e in (s['emoji'] or []) if e][:2]
    spots = SLOTS[:]; rnd.shuffle(spots)
    if s['kind'] == 'outro':
        spots = [(220, 1200), (860, 1200)]
    return [{'e': e, 'x': spots[k][0], 'y': spots[k][1], 'size': rnd.choice([140, 160, 180]),
             'delay': 0.3 + 0.6 * k, 'fx': rnd.choice(['bob', 'wiggle', 'pulse']), 'ph': rnd.random() * 6.28}
            for k, e in enumerate(em)]


def draw_emojis(frame, plan, t):
    for p in plan:
        lt = t - p['delay']
        if lt < 0:
            continue
        sc, ang, dy = ease_out_back(min(1, lt / 0.45)), 0, 0
        w = lt * 2 * math.pi
        if p['fx'] == 'bob':
            dy = 16 * math.sin(w * 0.9 + p['ph'])
        elif p['fx'] == 'wiggle':
            ang = 11 * math.sin(w * 1.3 + p['ph'])
        else:
            sc *= 1 + 0.07 * math.sin(w * 1.6 + p['ph'])
        size = max(8, int(p['size'] * sc))
        im = emoji_img(p['e'], p['size']).resize((size, size), Image.BILINEAR)
        if ang:
            im = im.rotate(ang, resample=Image.BILINEAR, expand=True)
        frame.alpha_composite(im, (int(p['x'] - im.width / 2), int(p['y'] + dy - im.height / 2)))


# ───────────────────────── 7) ô người dẫn (góc trên phải) ─────────────────────────
HOST_VID = None
HOST_POS = None
try:
    import hostcard
    _hv = hostcard.host_path(VOICE) or ''
    if os.path.exists(_hv) and str(P.get('host', '1')) != '0':
        _w, _h = 240, 283
        raw = subprocess.check_output(['ffmpeg', '-loglevel', 'error', '-i', _hv, '-an', '-vf', f'scale={_w}:{_h},fps={FPS}',
                                       '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'])
        n = len(raw) // (_w * _h * 3)
        _base, _mask, _pill = hostcard.frame_assets(_w, _h, radius=22)
        HOST_VID = []
        for k in range(n):
            fr = Image.frombytes('RGB', (_w, _h), raw[k * _w * _h * 3:(k + 1) * _w * _h * 3]).convert('RGBA')
            fr.putalpha(_mask)
            t_ = _base.copy(); t_.alpha_composite(fr, (6, 6)); t_.alpha_composite(_pill, (12, 6 + _h - _pill.height - 8)); HOST_VID.append(t_)
        if len(HOST_VID) > 2:
            HOST_VID = HOST_VID + HOST_VID[-2:0:-1]
        HOST_POS = (W - 40 - HOST_VID[0].width, 150)
        log('Đã nạp video người dẫn:', os.path.basename(_hv), n, 'khung')
except Exception as e:
    log('Không nạp được video người dẫn:', e); HOST_VID = None

# ───────────────────────── 8) lớp tĩnh từng đoạn ─────────────────────────
BRAND = pill('DẠO QUANH THẾ GIỚI', F_BRAND, ACC + (255,), INK)
EDPILL = pill(TH['name'], F_LABEL, (255, 255, 255, 40), (255, 255, 255, 240))
DATE_TXT = (S.get('date') or NOW.strftime('%d %b %Y')).upper()


def list_rows(maxw):
    rows = []
    for i, st in enumerate(stories):
        tb = text_block(st['headline'], F_LIST, maxw, shadow=True, lh=1.08, maxlines=2)
        rows.append(tb)
    return rows


LIST_W = 860
ROWS = list_rows(LIST_W)
NUMS = []
for i in range(N):
    im = Image.new('RGBA', (66, 66)); d = ImageDraw.Draw(im)
    d.ellipse([0, 0, 65, 65], fill=ACC + (255,))
    tw = F_NUM.getlength(str(i + 1)); d.text(((66 - tw) / 2, 6), str(i + 1), font=F_NUM, fill=INK)
    NUMS.append(im)
GAP = 26
LIST_H = sum(r.height for r in ROWS) + GAP * (N - 1)
LIST_Y = max(600, 1330 - LIST_H) if N > 4 else 700

for si, s in enumerate(segs):
    s['bg'] = make_bg(s['img'], (s['emoji'] or ['🌍'])[0], use_img=(s['kind'] == 'story'))
    s['zoom_in'] = si % 2 == 0; s['pan'] = rnd.choice([-1, 1])
    st = Image.new('RGBA', (W, H)); st.alpha_composite(SHADE); st.alpha_composite(CORNERS)
    st.alpha_composite(BRAND, (54, 72))
    st.alpha_composite(EDPILL, (54, 72 + BRAND.height + 14))
    st.alpha_composite(text_block(DATE_TXT, F_SMALL, 400, color=(235, 238, 245), shadow=False),
                       (60 + EDPILL.width + 10, 72 + BRAND.height + 18))
    if s['kind'] == 'intro':
        s['head'] = text_block(('TOP %d STORIES' % N), F_BIG, 980)
        s['head_y'] = LIST_Y - s['head'].height - 30
    elif s['kind'] == 'story':
        i = s['i']
        s['label_img'] = pill(f"STORY {i + 1}/{N}  ·  {s['tag']}", F_LABEL, ACC2 + (255,), (255, 255, 255))
        s['title_img'] = text_block(s['show'], F_TITLE, 970, maxlines=4)
        s['title_y'] = 860
        if s['source']:
            st.alpha_composite(text_block('Source: ' + s['source'][:40], F_SMALL, 700, color=(215, 220, 230), shadow=False),
                               (44, TICK_Y - 56))
        # chấm tiến độ các tin (bên trái, giữa màn hình)
        dd = ImageDraw.Draw(st)
        for k in range(N):
            y = 560 + k * 34
            if k == i:
                dd.rounded_rectangle([30, y - 4, 44, y + 22], radius=7, fill=ACC + (255,))
            else:
                dd.ellipse([31, y + 3, 43, y + 15], fill=(255, 255, 255, 110))
        if i + 1 < N:
            s['next_img'] = pill('NEXT ▸ ' + (stories[i + 1]['headline'][:46] + ('…' if len(stories[i + 1]['headline']) > 46 else '')),
                                 F_SMALL, (0, 0, 0, 170), (255, 255, 255, 235), padx=18, pady=8)
    else:
        s['head'] = text_block("THAT'S YOUR BRIEFING" if not SHORT else 'FULL BULLETIN ON OUR PAGE', F_BIG, 980, align='center')
        s['head_y'] = 640
        st.alpha_composite(text_block('Follow for a world briefing every morning & evening  ·  Sources in the comments',
                                      F_SMALL, 940, align='center', color=(230, 235, 245)), (60, 1000))
    s['static'] = st
    s['emo'] = plan_emojis(s)
    grp, cur = [], []
    for w in s['words']:
        cur.append(w)
        if len(cur) >= 6 or (len(cur) >= 3 and re.search(r'[.,;:!?]$', w[2])):
            grp.append(cur); cur = []
    if cur:
        grp.append(cur)
    s['subs'] = grp; s['subcache'] = {}
log('Đã dựng lớp tĩnh')

SUB_Y = 1520                                     # dòng phụ đề tiếng Anh (lời đọc)


def sub_img(s, gi, wi):
    key = (gi, wi)
    if key in s['subcache']:
        return s['subcache'][key]
    grp = s['subs'][gi]
    text = ' '.join(('*' + w[2] + '*') if k == wi else w[2] for k, w in enumerate(grp))
    tb = text_block(text, F_SUB, 940, align='center', shadow=False)
    box = Image.new('RGBA', (tb.width + 40, tb.height + 16)); d = ImageDraw.Draw(box)
    d.rounded_rectangle([0, 0, box.width - 1, box.height - 1], radius=26, fill=(0, 0, 0, 170))
    box.alpha_composite(tb, (20, 8))
    s['subcache'][key] = box
    return box


# ───────────────────────── 9) dựng khung ─────────────────────────
vid = f'{OUT}/video.mp4'
enc = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                        '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22',
                        '-pix_fmt', 'yuv420p', vid], stdin=subprocess.PIPE)
NF = int(TOTAL * FPS)
si = 0; t_start = time.time(); thumb = None
for fi in range(NF):
    t = fi / FPS
    while si < len(segs) - 1 and t >= segs[si + 1]['t0']:
        si += 1
    s = segs[si]; lt = t - s['t0']; k = min(1, lt / s['dur'])
    z = 1.0 + 0.12 * (k if s['zoom_in'] else 1 - k)
    cw, ch = int(BW / z), int(BH / z)
    cx = (BW - cw) / 2 + s['pan'] * (BW - cw) / 2 * (k - 0.5); cy = (BH - ch) / 2
    frame = s['bg'].crop((int(cx), int(cy), int(cx) + cw, int(cy) + ch)).resize((W, H), Image.BILINEAR).convert('RGBA')
    frame.alpha_composite(s['static'])
    deco = Image.new('RGBA', (W, H)); draw_particles(deco, t)
    # chấm LIVE nhấp nháy cạnh logo
    dd = ImageDraw.Draw(deco)
    la = int(120 + 135 * (0.5 + 0.5 * math.sin(t * 5)))
    lx0 = 54 + BRAND.width + 18
    dd.ellipse([lx0, 92, lx0 + 22, 114], fill=(255, 60, 60, la))
    dd.text((lx0 + 32, 84), 'LIVE', font=F_LABEL, fill=(255, 255, 255, 230))
    frame.alpha_composite(deco)
    a = min(1, lt / 0.4); off = int(60 * (1 - ease_out_back(a))) if a < 1 else 0
    if s['kind'] in ('intro', 'outro'):
        hd = sweep(s['head'], (lt - 0.3) / 1.0)
        frame.alpha_composite(fade(hd, a), ((W - hd.width) // 2 if s['kind'] == 'outro' else 44, s['head_y'] + off))
        if s['kind'] == 'intro':
            y = LIST_Y
            for i, r in enumerate(ROWS):
                ap = min(1, max(0, (lt - 0.9 - 0.7 * i) / 0.35))
                if ap > 0:
                    dx = int(80 * (1 - ap))
                    frame.alpha_composite(fade(NUMS[i], ap), (50 + dx, y + 4))
                    frame.alpha_composite(fade(r, ap), (130 + dx, y))
                y += r.height + GAP
    else:
        lab, ti = s['label_img'], s['title_img']
        ly = s['title_y'] - lab.height - 22
        frame.alpha_composite(fade(lab, a), (64, ly + off))
        frame.alpha_composite(fade(sweep(ti, (lt - 0.35) / 1.1), a), (54, s['title_y'] + off))
        if s.get('next_img') and lt > s['dur'] - 3.2:
            na = min(1, (lt - (s['dur'] - 3.2)) / 0.4)
            ni = s['next_img']
            frame.alpha_composite(fade(ni, na), (W - 40 - ni.width, TICK_Y - 70 - int(20 * (1 - na))))
    draw_emojis(frame, s['emo'], lt)
    # DÒNG PHỤ ĐỀ tiếng Anh theo lời đọc
    la_ = lt - s['lead']
    for gi, grp in enumerate(s['subs']):
        nxt = s['subs'][gi + 1][0][0] if gi + 1 < len(s['subs']) else s['dur']
        if grp[0][0] - 0.05 <= la_ <= nxt:
            wi = 0
            for k2, w in enumerate(grp):
                if la_ >= w[0]:
                    wi = k2
            b = sub_img(s, gi, wi)
            frame.alpha_composite(b, ((W - b.width) // 2, SUB_Y - b.height // 2))
            break
    if HOST_VID:
        frame.alpha_composite(HOST_VID[fi % len(HOST_VID)], HOST_POS)
    draw_ticker(frame, t)
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle([54, 40, W - 54, 48], radius=4, fill=(255, 255, 255, 70))
    d.rounded_rectangle([54, 40, 54 + int((W - 108) * t / TOTAL), 48], radius=4, fill=ACC + (255,))
    rgb = frame.convert('RGB')
    if thumb is None and s['kind'] == 'intro' and lt > 1.0 + 0.7 * N:
        thumb = rgb.copy(); thumb.save(f'{OUT}/thumb.jpg', quality=90)
    enc.stdin.write(rgb.tobytes())
    if fi % (FPS * 15) == 0:
        log(f'  khung {fi}/{NF} ({time.time() - t_start:.0f}s)')
enc.stdin.close(); enc.wait()
if enc.returncode:
    sys.exit('ffmpeg dựng hình lỗi')
log('Dựng hình xong', round(time.time() - t_start), 's')

# ───────────────────────── 10) âm thanh ─────────────────────────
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
    music = music or tracks[0]
cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-i', vid]
filt, labels = [], []
for i, s in enumerate(segs):
    cmd += ['-i', s['audio']]
    ms = int((s['t0'] + s['lead']) * 1000)
    filt.append(f'[{i + 1}:a]aresample=44100,adelay={ms}|{ms},volume=1.5[v{i}]'); labels.append(f'[v{i}]')
if music:
    mi = len(segs) + 1
    cmd += ['-stream_loop', '-1', '-i', music]
    filt.append(f'[{mi}:a]aresample=44100,volume=0.10,atrim=0:{TOTAL:.2f},afade=t=out:st={max(0, TOTAL - 2.5):.2f}:d=2.5[bg]')
    labels.append('[bg]')
filt.append(''.join(labels) + f'amix=inputs={len(labels)}:duration=longest:normalize=0,atrim=0:{TOTAL:.2f}[aout]')
final = f'{OUT}/final.mp4'
cmd += ['-filter_complex', ';'.join(filt), '-map', '0:v', '-map', '[aout]', '-c:v', 'copy', '-c:a', 'aac',
        '-b:a', '160k', '-movflags', '+faststart', final]
subprocess.check_call(cmd)
log('Video:', final, round(dur(final), 1), 's', os.path.getsize(final) // 1024, 'KB')

if PREVIEW or OFFLINE:
    shots = []
    marks = [segs[0]['t0'] + segs[0]['dur'] * 0.85] + [s['t0'] + s['dur'] * 0.5 for s in segs[1:]]
    for k, tt in enumerate(marks[:7]):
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

# ───────────────────────── 11) đăng ─────────────────────────
PAGE_ID = str(P['page_id']); TOKEN = os.environ.get(P.get('token_secret') or '', '')
if not TOKEN:
    sys.exit('Không có token Trang')
GV = 'https://graph.facebook.com/v23.0'


def full_text():
    out = [str(S.get('caption') or '').strip(), '', '🌍 ' + TH['name'] + ' – ' + DATE_TXT]
    for i, st in enumerate(stories):
        out += ['', f"{i + 1}. {st['headline']}", st['say'].strip()]
    return '\n'.join(out).strip().translate(_FIX)


length = dur(final)
post_id = vid_id = None
if KIND == 'story':
    ep = 'video_stories'
    r = requests.post(f'{GV}/{PAGE_ID}/{ep}', data={'upload_phase': 'start', 'access_token': TOKEN}, timeout=60)
    r.raise_for_status(); vid_id, up = r.json()['video_id'], r.json()['upload_url']
    with open(final, 'rb') as fh:
        u = requests.post(up, headers={'Authorization': 'OAuth ' + TOKEN, 'offset': '0', 'file_size': str(os.path.getsize(final))}, data=fh, timeout=600)
    u.raise_for_status()
    f = requests.post(f'{GV}/{PAGE_ID}/{ep}', data={'upload_phase': 'finish', 'video_id': vid_id, 'access_token': TOKEN}, timeout=120)
    log(f.status_code, f.text[:300]); f.raise_for_status()
    sys.exit(0)

cap = full_text()[:5000]
if length <= 89:
    r = requests.post(f'{GV}/{PAGE_ID}/video_reels', data={'upload_phase': 'start', 'access_token': TOKEN}, timeout=60)
    r.raise_for_status(); vid_id, up = r.json()['video_id'], r.json()['upload_url']
    with open(final, 'rb') as fh:
        u = requests.post(up, headers={'Authorization': 'OAuth ' + TOKEN, 'offset': '0', 'file_size': str(os.path.getsize(final))}, data=fh, timeout=600)
    u.raise_for_status()
    f = requests.post(f'{GV}/{PAGE_ID}/video_reels', data={'upload_phase': 'finish', 'video_id': vid_id,
                      'access_token': TOKEN, 'video_state': 'PUBLISHED', 'description': cap}, timeout=120)
    log(f.status_code, f.text[:300]); f.raise_for_status(); post_id = f.json().get('post_id')
else:
    files = {'source': open(final, 'rb')}
    if thumb is not None:
        files['thumb'] = open(f'{OUT}/thumb.jpg', 'rb')
    title = f"{TH['name'].title()} – {DATE_TXT.title()}"
    f = requests.post(f'https://graph-video.facebook.com/v23.0/{PAGE_ID}/videos', files=files,
                      data={'access_token': TOKEN, 'title': title, 'description': cap, 'published': 'true'}, timeout=900)
    log(f.status_code, f.text[:300]); f.raise_for_status(); vid_id = f.json().get('id')
for _ in range(18):
    st_ = requests.get(f'{GV}/{vid_id}', params={'fields': 'status,permalink_url', 'access_token': TOKEN}, timeout=30).json()
    log(st_)
    if (st_.get('status') or {}).get('video_status') in ('ready', 'error'):
        break
    time.sleep(10)

links = str(S.get('links') or '').strip()
if links:
    for target in dict.fromkeys([post_id, f'{PAGE_ID}_{vid_id}', vid_id]):
        if not target:
            continue
        cm = requests.post(f'{GV}/{target}/comments', data={'message': links, 'access_token': TOKEN}, timeout=60)
        log('Bình luận', target, cm.status_code, cm.text[:200])
        if cm.ok:
            break

try:
    import youtube
    yt_title = (S.get('title') or f"World News {TH['name'].title()} – {DATE_TXT.title()}")[:95]
    tags = [t.lstrip('#') for t in re.findall(r'#\w+', S.get('caption', ''))] + ['world news', 'news briefing']
    youtube.upload(final, yt_title, (full_text() + ('\n\n' + links if links else '')).strip(), tags)
except Exception as e:
    log('YouTube bỏ qua:', e)
