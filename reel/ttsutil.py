"""Gọi edge-tts bền hơn: thử lại có giãn cách tăng dần, rồi đổi sang giọng dự phòng cùng giới tính.

Dịch vụ giọng đọc của Microsoft đôi khi đóng kết nối ("close code 1006") với máy chủ GitHub;
thường chỉ cần chờ vài chục giây hoặc đổi giọng là được.
"""
import asyncio, os, time

MALE = ['en-US-AndrewNeural', 'en-US-GuyNeural', 'en-US-ChristopherNeural', 'en-GB-RyanNeural', 'en-US-BrianNeural']
FEMALE = ['en-US-AriaNeural', 'en-US-JennyNeural', 'en-GB-SoniaNeural', 'en-US-AvaNeural', 'en-US-EmmaNeural']
VI = {'vi-VN-HoaiMyNeural': 'vi-VN-NamMinhNeural', 'vi-VN-NamMinhNeural': 'vi-VN-HoaiMyNeural'}
WAITS = [4, 10, 20, 35, 50, 60]


def fallbacks(voice):
    if voice in VI:
        return [voice, VI[voice]]
    pool = FEMALE if any(n in voice for n in ('Aria', 'Jenny', 'Sonia', 'Ava', 'Emma', 'Michelle', 'Libby')) else MALE
    return [voice] + [v for v in pool if v != voice]


async def _speak(text, voice, rate, path, words):
    import edge_tts
    c = edge_tts.Communicate(text, voice, rate=rate, boundary='WordBoundary') if words is not None \
        else edge_tts.Communicate(text, voice, rate=rate)
    with open(path, 'wb') as f:
        async for ch in c.stream():
            if ch['type'] == 'audio':
                f.write(ch['data'])
            elif ch['type'] == 'WordBoundary' and words is not None:
                words.append((ch['offset'] / 1e7, (ch['offset'] + ch['duration']) / 1e7, ch['text']))


def speak(text, voice, rate, path, want_words=False, log=print):
    """Trả về (danh sách mốc từ hoặc None, giọng đã dùng). Ném lỗi nếu mọi cách đều hỏng."""
    last = None
    voices = fallbacks(voice)
    for vi, v in enumerate(voices[:4]):
        tries = 4 if vi == 0 else 2
        for k in range(tries):
            words = [] if want_words else None
            try:
                asyncio.run(_speak(text, v, rate, path, words))
                if os.path.exists(path) and os.path.getsize(path) > 1000:
                    if v != voice:
                        log(f'TTS: dùng giọng dự phòng {v}')
                    return words, v
                last = RuntimeError('tệp âm thanh rỗng')
            except Exception as e:
                last = e
            w = WAITS[min(k + vi, len(WAITS) - 1)]
            log(f'TTS lỗi ({v}, lần {k + 1}): {str(last)[:120]} → chờ {w}s')
            time.sleep(w)
    raise RuntimeError(f'TTS thất bại: {last}')
