"""Đăng video lên kênh YouTube (YouTube Data API v3, OAuth refresh token lưu trong GitHub Secrets).

Cần 3 secret: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN. Thiếu thì bỏ qua (không làm hỏng việc đăng Facebook).
Video dọc ≤ 3 phút được YouTube tự xếp vào Shorts.
"""
import os, re, json, time
import requests


def _token():
    cid, sec, rt = (os.environ.get(k, '').strip() for k in ('YT_CLIENT_ID', 'YT_CLIENT_SECRET', 'YT_REFRESH_TOKEN'))
    if not (cid and sec and rt):
        return None
    r = requests.post('https://oauth2.googleapis.com/token', data={
        'client_id': cid, 'client_secret': sec, 'refresh_token': rt, 'grant_type': 'refresh_token'}, timeout=30)
    if not r.ok:
        print('YouTube: không lấy được access token:', r.status_code, r.text[:200])
        return None
    return r.json().get('access_token')


def _clean(s, n):
    s = re.sub(r'[<>]', '', str(s or '')).strip()
    return s[:n]


def upload(path, title, description='', tags=None, synthetic=True, category='25'):
    """Tải video lên, trả về video id hoặc None. Không ném lỗi ra ngoài."""
    try:
        tok = _token()
        if not tok:
            print('YouTube: chưa cài khoá (YT_CLIENT_ID/YT_CLIENT_SECRET/YT_REFRESH_TOKEN) – bỏ qua')
            return None
        title = _clean(title, 100) or 'World in Focus'
        body = {
            'snippet': {'title': title, 'description': _clean(description, 4900),
                        'tags': [t[:30] for t in (tags or [])][:15], 'categoryId': category,
                        'defaultLanguage': 'en', 'defaultAudioLanguage': 'en'},
            'status': {'privacyStatus': os.environ.get('YT_PRIVACY', 'public'), 'selfDeclaredMadeForKids': False,
                       'containsSyntheticMedia': bool(synthetic), 'embeddable': True},
        }
        size = os.path.getsize(path)
        r = requests.post('https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status',
                          headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json; charset=UTF-8',
                                   'X-Upload-Content-Type': 'video/mp4', 'X-Upload-Content-Length': str(size)},
                          data=json.dumps(body), timeout=60)
        if not r.ok:
            print('YouTube: mở phiên tải lỗi', r.status_code, r.text[:300]); return None
        url = r.headers['Location']
        for k in range(3):
            with open(path, 'rb') as fh:
                u = requests.put(url, headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'video/mp4'},
                                 data=fh, timeout=900)
            if u.status_code in (200, 201):
                vid = u.json().get('id')
                print('YouTube: đã đăng https://youtu.be/' + str(vid))
                return vid
            print('YouTube: tải lỗi', u.status_code, u.text[:300]); time.sleep(5)
    except Exception as e:
        print('YouTube lỗi:', e)
    return None
