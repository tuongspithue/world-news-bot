"""Dạo quanh thế giới – BẢN TIN THẾ GIỚI dạng video (giữ mẫu navy + cam hiện tại; sáng/tối đổi sắc độ và hiệu ứng).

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


# ───────────────────────── theme: THỪA KẾ mẫu bản tin hiện tại (nền xanh navy + cam, thẻ bo góc) ─────────────────────────
ED = (S.get('edition') or ('morning' if NOW.hour < 11 else 'noon' if NOW.hour < 16 else 'evening')).lower()
ORANGE = (245, 166, 35)
THEMES = {   # chỉ đổi sắc độ navy, màu phụ và hiệu ứng hạt theo buổi; bố cục giữ như mẫu cũ
    'morning': dict(navy=(11, 42, 91), card=(30, 64, 118), acc2=(255, 214, 120), fx='bokeh', vi='SÁNG', greet='Good morning'),
    'noon':    dict(navy=(10, 46, 84), card=(28, 70, 112), acc2=(120, 220, 200), fx='bokeh', vi='TRƯA', greet='Hello'),
    'evening': dict(navy=(7, 24, 56), card=(24, 48, 96), acc2=(120, 205, 255), fx='stars', vi='TỐI', greet='Good evening'),
}
TH = THEMES.get(ED, THEMES['evening'])
NAVY, CARD, ACC, ACC2 = TH['navy'], TH['card'], ORANGE, TH['acc2']
LANG = (S.get('lang') or 'en').lower()          # toàn bộ chữ trên video bằng tiếng Anh (lang='vi' để dùng lại tiếng Việt)
EN_ED = {'morning': 'MORNING', 'noon': 'MIDDAY', 'evening': 'EVENING'}.get(ED, 'EVENING')
ED_NAME = (S.get('ed_name') or ('BẢN TIN THẾ GIỚI ' + TH['vi'])).upper() if LANG == 'vi' else EN_ED + ' BRIEFING'
ED_DATE = (S.get('ed_date') or NOW.strftime('%d/%m/%Y')) if LANG == 'vi' else NOW.strftime('%A, %d %B %Y')
BRAND = S.get('brand') or ('DẠO QUANH THẾ GIỚI' if LANG == 'vi' else 'WALK AROUND THE WORLD')

# ───────────────────────── 1) đoạn kịch bản ─────────────────────────
stories = [s for s in (S.get('stories') or []) if str(s.get('say', '')).strip() and str(s.get('headline', '')).strip()]
if len(stories) < 2:
    sys.exit('Bản tin quá ít tin')
N = len(stories)
import countries
for st in stories:
    st['vi'] = ((st.get('vi') if LANG == 'vi' else '') or st['headline']).strip()
    cc = [c for c in (st.get('countries') or []) if isinstance(c, str) and len(c) == 2]
    st['flags'] = [countries.flag_emoji(c) for c in (cc or countries.detect(st['headline'] + ' . ' + st['say'], 3))][:3]
segs = [{'kind': 'intro', 'say': S.get('intro') or f"{TH['greet']}! Here are the top {N} world stories right now.", 'emoji': []}]
if not SHORT:
    for i, st in enumerate(stories):
        segs.append({'kind': 'story', 'i': i, 'say': st['say'], 'emoji': (st.get('emoji') or [])[:2],
                     'tag': str(st.get('tag') or 'WORLD').upper()[:14], 'source': st.get('source') or ''})
segs.append({'kind': 'outro', 'say': S.get('outro') or ("That's your briefing. Follow the page for the next one!" if not SHORT
             else 'Watch the full bulletin on our page. Follow for daily world news!'), 'emoji': ['👍']})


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
    extra = max(0.6, 1.0 + 0.6 * N - d) if s['kind'] == 'intro' else 0.6
    s.update(audio=a, words=words, lead=lead, dur=lead + d + extra)
TOTAL = sum(s['dur'] for s in segs)
t0 = 0
for s in segs:
    s['t0'] = t0; t0 += s['dur']
log('Tổng thời lượng', round(TOTAL, 1), 's; giọng', VOICE, RATE, '; đoạn', len(segs), '; theme', ED)


# ───────────────────────── 3) ảnh ─────────────────────────
def fetch(url, page=''):
    if OFFLINE and os.path.exists(url):
        return open(url, 'rb').read()
    r = None
    for hd in (dict(UA, Referer=page) if page else UA, UA, {'User-Agent': 'facebookexternalhit/1.1'}):
        try:
            r = requests.get(url, headers=hd, timeout=40)
            if r.ok and len(r.content) > 5000:
                break
        except Exception as e:
            log('tải lại', e)
    r.raise_for_status()
    return r.content


def get_img(url, page=''):
    im = Image.open(io.BytesIO(fetch(url, page))).convert('RGB')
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

# ảnh danh sách bản tin (đúng mẫu đang dùng, dựng bằng Slides trong Apps Script)
LIST_PNG = None
_lp = str(P.get('list_png') or S.get('list_png') or '').strip() if LANG == 'vi' else ''   # ảnh danh sách (Slides) đang là tiếng Việt
if _lp:
    try:
        src = _lp if (OFFLINE and os.path.exists(_lp)) else f'https://drive.usercontent.google.com/download?id={_lp}&export=download&confirm=t'
        LIST_PNG = Image.open(io.BytesIO(fetch(src))).convert('RGB')
        log('Đã tải ảnh danh sách bản tin', LIST_PNG.size)
    except Exception as e:
        log('Không tải được ảnh danh sách:', e)


def cover(im, w, h):
    sc = max(w / im.width, h / im.height)
    im = im.resize((max(w, int(im.width * sc + 1)), max(h, int(im.height * sc + 1))), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


# ───────────────────────── 4) chữ ─────────────────────────
F_ED = FONT('BeVietnamPro-ExtraBold', 70)
F_VI = FONT('BeVietnamPro-Bold', 50)
F_EN = FONT('Poppins-SemiBold', 34)
F_ROW = FONT('BeVietnamPro-SemiBold', 30)
F_ROWN = FONT('BeVietnamPro-ExtraBold', 26)
F_NUM = FONT('BeVietnamPro-ExtraBold', 66)
F_PILL = FONT('BeVietnamPro-ExtraBold', 24)
F_DATE = FONT('BeVietnamPro-Medium', 28)
F_SUB = FONT('Poppins-Bold', 44)
F_SMALL = FONT('BeVietnamPro-Medium', 26)
F_TICK = FONT('Poppins-SemiBold', 30)
F_BIG = FONT('BeVietnamPro-ExtraBold', 76)

_FIX = str.maketrans({'\u2010': '-', '\u2011': '-', '\u2012': '-', '\u2013': '–', '\u2015': '—', '\u00a0': ' ',
                      '\u202f': ' ', '\u2009': ' ', '\u200b': '', '\u2060': ''})


def wrap(text, font, maxw):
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


def text_block(text, font, maxw, align='left', color=(255, 255, 255), hl=None, shadow=False, lh=1.15, maxlines=None):
    lines = wrap(text, font, maxw)
    if maxlines and len(lines) > maxlines:
        lines = lines[:maxlines]
        w, h = lines[-1][-1]; lines[-1][-1] = (w.rstrip('.,;:') + '…', h)
    asc, desc = font.getmetrics(); lhpx = int((asc + desc) * lh)
    img = Image.new('RGBA', (maxw + 20, lhpx * len(lines) + 16)); d = ImageDraw.Draw(img)
    sp = font.getlength(' ')
    for li, ln in enumerate(lines):
        lw = sum(font.getlength(w) for w, _ in ln) + sp * (len(ln) - 1)
        x = 10 + ((maxw - lw) / 2 if align == 'center' else 0); y = 8 + li * lhpx
        for w, h in ln:
            if shadow:
                d.text((x + 3, y + 4), w, font=font, fill=(0, 0, 0, 160))
            d.text((x, y), w, font=font, fill=(hl or ACC) if h else color)
            x += font.getlength(w) + sp
    return img


def pill(text, font, bg, fg, padx=18, pady=8, radius=None):
    w = int(font.getlength(text)) + padx * 2; asc, desc = font.getmetrics(); h = asc + desc + pady * 2
    im = Image.new('RGBA', (w, h)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=h // 2 if radius is None else radius, fill=bg)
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
            try:
                r = requests.get('https://raw.githubusercontent.com/jdecked/twemoji/main/assets/svg/' + nm + '.svg', timeout=20)
                if r.ok and b'<svg' in r.content[:300]:
                    png = cairosvg.svg2png(bytestring=r.content, output_width=size, output_height=size)
                    im = Image.open(io.BytesIO(png)).convert('RGBA'); break
            except Exception as e:
                log('emoji lỗi', ch, e)
    if im is None:
        im = Image.new('RGBA', (size, size)); d = ImageDraw.Draw(im)
        d.ellipse([4, 4, size - 4, size - 4], fill=ACC + (235,))
    _emo_cache[key] = im
    return im


def draw_emojis(frame, plan, t):
    for p in plan:
        lt = t - p['delay']
        if lt < 0:
            continue
        sc, ang, dy = ease_out_back(min(1, lt / 0.45)), 0, 0
        w = lt * 2 * math.pi
        if p['fx'] == 'bob':
            dy = 14 * math.sin(w * 0.9 + p['ph'])
        elif p['fx'] == 'wiggle':
            ang = 11 * math.sin(w * 1.3 + p['ph'])
        else:
            sc *= 1 + 0.07 * math.sin(w * 1.6 + p['ph'])
        size = max(8, int(p['size'] * sc))
        im = emoji_img(p['e'], p['size']).resize((size, size), Image.BILINEAR)
        if ang:
            im = im.rotate(ang, resample=Image.BILINEAR, expand=True)
        frame.alpha_composite(im, (int(p['x'] - im.width / 2), int(p['y'] + dy - im.height / 2)))


# ───────────────────────── 6) trang trí ─────────────────────────
PARTS = []
for k in range(40 if TH['fx'] == 'stars' else 22):
    PARTS.append(dict(x=rnd.uniform(0, W), y=rnd.uniform(0, H), r=rnd.uniform(1.5, 4) if TH['fx'] == 'stars' else rnd.uniform(8, 22),
                      sp=rnd.uniform(0.6, 1.6), ph=rnd.uniform(0, 6.28), vy=rnd.uniform(12, 34)))


def draw_particles(d, t, ymin=0):
    for p in PARTS:
        if TH['fx'] == 'stars':
            if p['y'] < ymin:
                continue
            a = int(40 + 150 * (0.5 + 0.5 * math.sin(t * 2.4 * p['sp'] + p['ph'])))
            x, y, r = p['x'], p['y'], p['r']
            d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, a))
            if r > 3.3:
                d.line([(x - 3 * r, y), (x + 3 * r, y)], fill=(255, 255, 255, a // 3), width=2)
                d.line([(x, y - 3 * r), (x, y + 3 * r)], fill=(255, 255, 255, a // 3), width=2)
        else:
            y = (p['y'] - p['vy'] * t) % (H + 60) - 30
            if y < ymin:
                continue
            x = p['x'] + 16 * math.sin(t * 0.7 * p['sp'] + p['ph'])
            a = int(14 + 22 * (0.5 + 0.5 * math.sin(t * 1.3 * p['sp'] + p['ph'])))
            r = p['r']
            d.ellipse([x - r, y - r, x + r, y + r], fill=ACC2 + (a,))


def sweep_band(w, h, k, strength=150, width=60):
    band = Image.new('L', (w, h), 0); bd = ImageDraw.Draw(band)
    cx = -250 + (w + 500) * k
    for j in range(-width, width + 1, 6):
        a = int(strength * (1 - abs(j) / width))
        bd.polygon([(cx + j, 0), (cx + j + 6, 0), (cx + j + 6 - h * 0.35, h), (cx + j - h * 0.35, h)], fill=a)
    return band


def sweep(img, k):
    if k <= 0 or k >= 1:
        return img
    w, h = img.size
    band = ImageChops.multiply(sweep_band(w, h, k), img.getchannel('A'))
    out = img.copy()
    out.alpha_composite(Image.merge('RGBA', (Image.new('L', (w, h), 255),) * 3 + (band,)))
    return out


TICK_TXT = '   •   '.join(st['headline'] for st in stories) + '   •   '
_tw = int(F_TICK.getlength(TICK_TXT)) + 10
TICK = Image.new('RGBA', (_tw * 2, 52)); _td = ImageDraw.Draw(TICK)
for k in range(2):
    _td.text((k * _tw, 8), TICK_TXT.translate(_FIX), font=F_TICK, fill=(255, 255, 255, 230))
TICK_LABEL = pill('WORLD NEWS', F_PILL, ACC + (255,), NAVY, padx=16, pady=8)
TICK_Y = H - 84


def draw_ticker(frame, t):
    d = ImageDraw.Draw(frame)
    d.rectangle([0, TICK_Y, W, H], fill=tuple(int(c * 0.6) for c in NAVY) + (255,))
    d.rectangle([0, TICK_Y, W, TICK_Y + 3], fill=ACC + (255,))
    off = int(t * 110) % _tw
    lx = TICK_LABEL.width + 30
    frame.alpha_composite(TICK.crop((off, 0, off + W - lx, 52)), (lx, TICK_Y + 14))
    frame.alpha_composite(TICK_LABEL, (14, TICK_Y + 14))


# ───────────────────────── 7) ô người dẫn (góc trên phải) ─────────────────────────
HOST_VID, HOST_POS = None, None
try:
    import hostcard
    _hv = hostcard.host_path(VOICE) or ''
    if os.path.exists(_hv) and str(P.get('host', '1')) != '0':
        _w, _h = 230, 271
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
        HOST_POS = (W - 34 - HOST_VID[0].width, 64)
        log('Đã nạp video người dẫn:', os.path.basename(_hv), n, 'khung')
except Exception as e:
    log('Không nạp được video người dẫn:', e); HOST_VID = None

# ───────────────────────── 8) bố cục theo mẫu cũ ─────────────────────────
HERO_H = 600                                   # ảnh đầu trang thấp hơn để 6 tin + dòng lời không bị che
PILL_BRAND = pill(BRAND, F_PILL, ACC + (255,), NAVY, radius=6)
ED_IMG = text_block(ED_NAME, F_ED, 1000, shadow=True)
DATE_IMG = text_block(ED_DATE, F_DATE, 600, color=(225, 232, 245))


def hero_over():
    """Lớp phủ trên ảnh đầu trang: tối dần xuống + nhãn cam + tên bản tin + ngày (như mẫu)."""
    o = Image.new('RGBA', (W, HERO_H)); d = ImageDraw.Draw(o)
    for y in range(HERO_H):
        k = max(0, (y - 230) / (HERO_H - 230))
        d.line([(0, y), (W, y)], fill=NAVY + (int(235 * k ** 1.3),))
    y0 = HERO_H - 30 - DATE_IMG.height - ED_IMG.height - PILL_BRAND.height - 10
    o.alpha_composite(PILL_BRAND, (44, y0))
    o.alpha_composite(ED_IMG, (30, y0 + PILL_BRAND.height + 6))
    o.alpha_composite(DATE_IMG, (32, y0 + PILL_BRAND.height + 6 + ED_IMG.height - 8))
    return o


HERO_OVER = hero_over()


def hero_src(idx, emoji='🌍'):
    if idx in IMGS:
        return cover(IMGS[idx], int(W * 1.12), int(HERO_H * 1.12))
    g = Image.new('RGB', (int(W * 1.12), int(HERO_H * 1.12)), TH['card']); d = ImageDraw.Draw(g)
    for y in range(g.height):
        k = y / g.height
        d.line([(0, y), (g.width, y)], fill=tuple(int(TH['card'][j] * (1 - k) + NAVY[j] * k) for j in range(3)))
    try:
        e = emoji_img(emoji, 420).copy(); e.putalpha(e.getchannel('A').point(lambda v: int(v * 0.35)))
        g.paste(e, ((g.width - 420) // 2, 60), e)
    except Exception:
        pass
    return g


def num_box(n, size, active):
    im = Image.new('RGBA', (size, size)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=size // 7, fill=(ACC if active else (20, 50, 100)) + (255,))
    f = F_NUM if size > 80 else F_ROWN
    tw = f.getlength(str(n)); asc, desc = f.getmetrics()
    d.text(((size - tw) / 2, (size - asc - desc) / 2 - 2), str(n), font=f, fill=(255, 255, 255))
    return im


def mini_list(cur, y0):
    """Danh sách rút gọn các tin, tin đang đọc tô sáng (giống thẻ trong mẫu)."""
    layer = Image.new('RGBA', (W, H)); d = ImageDraw.Draw(layer)
    rh, gap = 58, 10
    for k, st in enumerate(stories):
        y = y0 + k * (rh + gap)
        on = k == cur
        d.rounded_rectangle([40, y, W - 40, y + rh], radius=12, fill=(CARD if on else tuple(int(c * 0.8 + 6) for c in CARD)) + (255 if on else 150,))
        if on:
            d.rounded_rectangle([40, y, 50, y + rh], radius=5, fill=ACC + (255,))
        layer.alpha_composite(num_box(k + 1, 42, on), (62, y + 8))
        tb = text_block(st['vi'], F_ROW, 800 if st['flags'] else 860, color=(255, 255, 255) if on else (200, 210, 228), maxlines=1, lh=1.0)
        layer.alpha_composite(tb, (116, y + 5))
        if st['flags']:
            fl = emoji_img(st['flags'][0], 40)
            layer.alpha_composite(fl if on else fade(fl, 0.6), (W - 40 - 18 - 40, y + 9))
    return layer, y0 + N * (rh + gap)


SUB_Y = 1690
segs_static = []
for si, s in enumerate(segs):
    s['zoom_in'] = si % 2 == 0
    if s['kind'] == 'story':
        i = s['i']; st = stories[i]
        s['hero'] = hero_src(i, (s['emoji'] or ['🌍'])[0])
        base = Image.new('RGBA', (W, H), NAVY + (255,)); d = ImageDraw.Draw(base)
        d.rectangle([0, HERO_H, W, HERO_H + 6], fill=ACC + (255,))
        vi = text_block(st['vi'], F_VI, 740, maxlines=3, lh=1.12)
        en = text_block(st['headline'] if LANG == 'vi' else (st.get('source') or ''), F_EN, 740, color=ACC, maxlines=2, lh=1.1)
        ch = max(190, vi.height + en.height + 56)
        y0 = HERO_H + 34
        d.rounded_rectangle([40, y0, W - 40, y0 + ch], radius=18, fill=CARD + (255,))
        base.alpha_composite(num_box(i + 1, 120, True), (64, y0 + 30))
        s['vi_img'], s['vi_pos'] = vi, (206, y0 + 22)
        base.alpha_composite(en, (206, y0 + 22 + vi.height + 6))
        tagp = pill(f"{'TIN' if LANG == 'vi' else 'STORY'} {i + 1}/{N}  ·  {s['tag']}", F_PILL, ACC2 + (255,), NAVY)
        s['tag_img'] = tagp
        ml, yend = mini_list(i, y0 + ch + 28)
        base.alpha_composite(ml)
        if s['source']:
            base.alpha_composite(text_block(('Nguồn: ' if LANG == 'vi' else 'Source: ') + s['source'][:40], F_SMALL, 700, color=(170, 185, 210)), (36, yend + 2))
        s['base'] = base
        s['emo'] = [{'e': e, 'x': [985, 540][k], 'y': [y0 + ch - 50, 330][k], 'size': [86, 150][k], 'delay': 0.4 + 0.6 * k,
                     'fx': rnd.choice(['bob', 'wiggle', 'pulse']), 'ph': rnd.random() * 6.28} for k, e in enumerate(s['emoji'][:2])]
        s['flags'] = st['flags']
        if i + 1 < N:
            nx = stories[i + 1]['vi']
            s['next_img'] = pill(('TIẾP THEO ▸ ' if LANG == 'vi' else 'UP NEXT ▸ ') + (nx[:40] + ('…' if len(nx) > 40 else '')), F_SMALL, (0, 0, 0, 170), (255, 255, 255, 235))
    elif s['kind'] == 'intro':
        if LIST_PNG is not None:
            _lp = cover(LIST_PNG, int(W * 1.03), int(H * 1.03))
            _bgc = _lp.getpixel((_lp.width // 2, _lp.height - 6))
            s['full'] = Image.new('RGB', _lp.size, _bgc); s['full'].paste(_lp, (0, -150))
        else:
            s['hero'] = hero_src(0)
            base = Image.new('RGBA', (W, H), NAVY + (255,)); d = ImageDraw.Draw(base)
            d.rectangle([0, HERO_H, W, HERO_H + 6], fill=ACC + (255,))
            rows = Image.new('RGBA', (W, H)); y = HERO_H + 40
            for k, st in enumerate(stories):
                tb = text_block(st['vi'], FONT('BeVietnamPro-Bold', 40 if N <= 4 else 32), 800, maxlines=2)
                hgt = max(96, tb.height + 24)
                d.rounded_rectangle([40, y, W - 40, y + hgt], radius=16, fill=CARD + (255,))
                base.alpha_composite(num_box(k + 1, 84, k == 0), (60, y + (hgt - 84) // 2))
                base.alpha_composite(tb, (164, y + (hgt - tb.height) // 2))
                y += hgt + 12
            s['base'] = base
        s['emo'] = []
    else:
        s['hero'] = hero_src(0)
        base = Image.new('RGBA', (W, H), NAVY + (255,)); d = ImageDraw.Draw(base)
        d.rectangle([0, HERO_H, W, HERO_H + 6], fill=ACC + (255,))
        t1 = text_block(('CẢM ƠN BẠN ĐÃ THEO DÕI' if not SHORT else 'XEM ĐẦY ĐỦ BẢN TIN TRÊN TRANG') if LANG == 'vi' else ('THANKS FOR WATCHING' if not SHORT else 'FULL BULLETIN ON OUR PAGE'), F_BIG, 980, align='center', lh=1.1)
        base.alpha_composite(t1, ((W - t1.width) // 2, 840))
        t2 = text_block(("Thanks for watching!" if not SHORT else 'Full bulletin on our page') if LANG == 'vi' else ('See you in the next briefing!' if not SHORT else 'Follow for daily world news'), F_EN, 900, align='center', color=ACC)
        yy = 840 + t1.height + 10
        base.alpha_composite(t2, ((W - t2.width) // 2, yy))
        d.rectangle([W // 2 - 70, yy + 90, W // 2 + 70, yy + 96], fill=ACC + (255,))
        t3 = text_block('Đọc chi tiết từng tin trên trang Dạo quanh thế giới' if LANG == 'vi' else 'Follow for a world briefing every morning & evening', F_ROW, 980, align='center', color=ACC)
        base.alpha_composite(t3, ((W - t3.width) // 2, yy + 120))
        t4 = text_block('facebook.com/warkaroundtheworld  ·  ' + ('Nguồn tin ở bình luận đầu tiên' if LANG == 'vi' else 'Sources in the first comment'), F_SMALL, 980, align='center', color=(200, 210, 228))
        base.alpha_composite(t4, ((W - t4.width) // 2, yy + 175))
        s['base'] = base
        s['emo'] = [{'e': '👍', 'x': 540, 'y': 360, 'size': 170, 'delay': 0.4, 'fx': 'pulse', 'ph': 0}]
    grp, cur = [], []
    for w in s['words']:
        cur.append(w)
        if len(cur) >= 6 or (len(cur) >= 3 and re.search(r'[.,;:!?]$', w[2])):
            grp.append(cur); cur = []
    if cur:
        grp.append(cur)
    s['subs'] = grp; s['subcache'] = {}
log('Đã dựng lớp tĩnh')


def sub_img(s, gi, wi):
    key = (gi, wi)
    if key in s['subcache']:
        return s['subcache'][key]
    grp = s['subs'][gi]
    text = ' '.join(('*' + w[2] + '*') if k == wi else w[2] for k, w in enumerate(grp))
    tb = text_block(text, F_SUB, 960, align='center')
    box = Image.new('RGBA', (tb.width + 36, tb.height + 12)); d = ImageDraw.Draw(box)
    d.rounded_rectangle([0, 0, box.width - 1, box.height - 1], radius=24, fill=(0, 0, 0, 175))
    box.alpha_composite(tb, (18, 6))
    s['subcache'][key] = box
    return box


def hero_frame(s, k):
    src = s['hero']
    z = 1.0 + 0.1 * (k if s['zoom_in'] else 1 - k)
    cw, ch = int(src.width / z / 1.12 * 1.0), int(src.height / z / 1.12)
    cw, ch = max(cw, W), max(ch, HERO_H)
    cw, ch = min(cw, src.width), min(ch, src.height)
    cx = (src.width - cw) * (0.5 + 0.4 * (k - 0.5) * (1 if s['zoom_in'] else -1)); cy = (src.height - ch) / 2
    return src.crop((int(cx), int(cy), int(cx) + cw, int(cy) + ch)).resize((W, HERO_H), Image.BILINEAR)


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
    if 'full' in s:                                   # mở đầu: đúng ảnh danh sách mẫu cũ, zoom rất nhẹ + vệt sáng
        src = s['full']; z = 1.0 + 0.03 * k
        cw, ch = int(src.width / z), int(src.height / z)
        frame = src.crop(((src.width - cw) // 2, (src.height - ch) // 2, (src.width - cw) // 2 + cw, (src.height - ch) // 2 + ch)).resize((W, H), Image.BILINEAR).convert('RGBA')
        ph = (lt % 3.6) / 1.4
        if ph < 1:
            band = sweep_band(W, H, ph, strength=45, width=110)
            frame.alpha_composite(Image.merge('RGBA', (Image.new('L', (W, H), 255),) * 3 + (band,)))
    else:
        frame = s['base'].copy()
        frame.paste(hero_frame(s, k), (0, 0))
        frame.alpha_composite(HERO_OVER, (0, 0))
        if s['kind'] == 'story':
            a = min(1, lt / 0.45); off = int(50 * (1 - ease_out_back(a))) if a < 1 else 0
            frame.alpha_composite(fade(sweep(s['vi_img'], (lt - 0.4) / 1.1), a), (s['vi_pos'][0], s['vi_pos'][1] + off))
            for fk, fe in enumerate(s.get('flags') or []):
                fa = lt - 0.5 - 0.35 * fk
                if fa > 0:
                    sc = ease_out_back(min(1, fa / 0.4)); sz = max(8, int(92 * sc))
                    fim = emoji_img(fe, 92).resize((sz, sz), Image.BILINEAR)
                    card = Image.new('RGBA', (sz + 16, sz + 16)); ImageDraw.Draw(card).rounded_rectangle([0, 6, sz + 15, sz + 9], radius=14, fill=(255, 255, 255, 210))
                    card.alpha_composite(fim, (8, 8))
                    card = card.rotate(4 * math.sin(lt * 2.2 + fk), resample=Image.BILINEAR, expand=True)
                    frame.alpha_composite(card, (44 + fk * 124, 58))
            tg = s['tag_img']
            frame.alpha_composite(fade(tg, a), (44, HERO_H - 30 - DATE_IMG.height - ED_IMG.height - PILL_BRAND.height - 10 - tg.height - 14))
            if s.get('next_img') and lt > s['dur'] - 3.0:
                na = min(1, (lt - (s['dur'] - 3.0)) / 0.4); ni = s['next_img']
                frame.alpha_composite(fade(ni, na), (W - 40 - ni.width, SUB_Y - 140))
    deco = Image.new('RGBA', (W, H)); dd = ImageDraw.Draw(deco)
    draw_particles(dd, t, ymin=0 if 'full' in s else HERO_H + 10)
    if 'full' not in s:
        la = int(120 + 135 * (0.5 + 0.5 * math.sin(t * 5)))
        lx0, ly0 = 44 + PILL_BRAND.width + 16, HERO_H - 30 - DATE_IMG.height - ED_IMG.height - PILL_BRAND.height - 10
        dd.ellipse([lx0, ly0 + 8, lx0 + 18, ly0 + 26], fill=(255, 60, 60, la))
        dd.text((lx0 + 26, ly0 + 2), 'LIVE', font=F_PILL, fill=(255, 255, 255, 235))
    frame.alpha_composite(deco)
    draw_emojis(frame, s['emo'], lt)
    # DÒNG LỜI (phụ đề) tiếng Anh theo giọng đọc
    la_ = lt - s['lead']
    sy = 1812 if 'full' in s else SUB_Y
    for gi, grp in enumerate(s['subs']):
        nxt = s['subs'][gi + 1][0][0] if gi + 1 < len(s['subs']) else s['dur']
        if grp[0][0] - 0.05 <= la_ <= nxt:
            wi = 0
            for k2, w in enumerate(grp):
                if la_ >= w[0]:
                    wi = k2
            b = sub_img(s, gi, wi)
            frame.alpha_composite(b, ((W - b.width) // 2, sy - b.height // 2))
            break
    if HOST_VID:
        frame.alpha_composite(HOST_VID[fi % len(HOST_VID)], HOST_POS)
    if 'full' not in s:
        draw_ticker(frame, t)
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle([40, 24, W - 40, 30], radius=3, fill=(255, 255, 255, 70))
    d.rounded_rectangle([40, 24, 40 + int((W - 80) * t / TOTAL), 30], radius=3, fill=ACC + (255,))
    rgb = frame.convert('RGB')
    if thumb is None and s['kind'] == 'intro' and lt > 1.0:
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
    if LANG != 'vi':
        tags = ['#WorldNews', '#NewsBriefing', '#DailyNews']
        for st in stories:
            for f in (st.get('flags') or [])[:1]:
                pass
            t = '#' + re.sub(r'[^A-Za-z0-9]', '', str(st.get('tag') or '').title())
            if len(t) > 3 and t not in tags:
                tags.append(t)
        out = ['🌍 ' + ED_NAME.title() + ' – ' + ED_DATE]
        for i, st in enumerate(stories):
            out += ['', f"{i + 1}. {st['headline']}", st['say'].strip()]
        out += ['', '🔗 Sources are in the first comment. Follow for a world briefing every morning & evening!', '', ' '.join(tags[:10])]
        return '\n'.join(out).strip().translate(_FIX)
    out = [str(S.get('caption') or '').strip(), '', '🌍 ' + ED_NAME + ' – ' + ED_DATE]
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
    title = f"{ED_NAME} – {ED_DATE}"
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
if LANG != 'vi':
    links = '\n\n'.join(f"{i + 1}. {st['headline']}" + (f" ({st['source']})" if st.get('source') else '') + (f"\n{st['page']}" if st.get('page') else '')
                          for i, st in enumerate(stories))
    links = ('🔗 Sources:\n\n' + links) if links else ''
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
    yt_title = (S.get('title') or f"World News Bulletin – {NOW.strftime('%d %b %Y')}")[:95]
    tags = [t.lstrip('#') for t in re.findall(r'#\w+', S.get('caption', ''))] + ['world news', 'news briefing']
    youtube.upload(final, yt_title, (full_text() + ('\n\n' + links if links else '')).strip(), tags)
except Exception as e:
    log('YouTube bỏ qua:', e)
