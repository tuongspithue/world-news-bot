"""Nhận diện quốc gia được nhắc tới trong tin (tiếng Anh/Việt) → mã ISO2 → emoji cờ (Twemoji)."""
import re

C = {
 'US': 'united states|u\\.s\\.|usa|america|american|americans|washington|white house|pentagon|trump|biden|mỹ|hoa kỳ',
 'CN': 'china|chinese|beijing|xi jinping|trung quốc|bắc kinh', 'RU': 'russia|russian|moscow|kremlin|putin|nga',
 'UA': 'ukraine|ukrainian|kyiv|kiev|zelensky|crimea', 'VN': 'vietnam|viet nam|vietnamese|hanoi|việt nam|hà nội',
 'JP': 'japan|japanese|tokyo|nhật bản', 'KR': 'south korea|korean|seoul|hàn quốc', 'KP': 'north korea|pyongyang|triều tiên',
 'IN': 'india|indian|new delhi|modi|ấn độ', 'PK': 'pakistan|pakistani', 'GB': 'united kingdom|britain|british|london|anh quốc|vương quốc anh',
 'FR': 'france|french|paris|macron|pháp', 'DE': 'germany|german|berlin|đức', 'IT': 'italy|italian|rome',
 'ES': 'spain|spanish|madrid|tây ban nha', 'PT': 'portugal|portuguese|bồ đào nha', 'NL': 'netherlands|dutch|hà lan',
 'BE': 'belgium|belgian|brussels|bỉ', 'CH': 'switzerland|swiss|geneva|thụy sĩ', 'SE': 'sweden|swedish|thụy điển',
 'NO': 'norway|norwegian|na uy', 'FI': 'finland|finnish|phần lan', 'DK': 'denmark|danish|greenland|đan mạch', 'PL': 'poland|polish|warsaw|ba lan',
 'GR': 'greece|greek|hy lạp', 'TR': 'turkey|türkiye|turkish|ankara|erdogan|thổ nhĩ kỳ', 'IL': 'israel|israeli|netanyahu|tel aviv',
 'PS': 'palestine|palestinian|palestinians|gaza|west bank|hamas', 'IR': 'iran|iranian|tehran', 'IQ': 'iraq|iraqi|baghdad', 'SY': 'syria|syrian|damascus',
 'LB': 'lebanon|lebanese|hezbollah|beirut', 'SA': 'saudi|riyadh|ả rập xê út', 'AE': 'uae|emirates|dubai|abu dhabi',
 'QA': 'qatar|doha', 'EG': 'egypt|egyptian|cairo|ai cập', 'YE': 'yemen|houthi', 'AF': 'afghanistan|afghan|taliban',
 'CA': 'canada|canadian|ottawa', 'MX': 'mexico|mexican', 'BR': 'brazil|brazilian|brasília|lula', 'AR': 'argentina|argentine|buenos aires',
 'CL': 'chile|chilean', 'CO': 'colombia|colombian', 'VE': 'venezuela|venezuelan|caracas', 'CU': 'cuba|cuban|havana',
 'AU': 'australia|australian|canberra|sydney|úc', 'NZ': 'new zealand|wellington', 'ID': 'indonesia|indonesian|jakarta',
 'MY': 'malaysia|malaysian|kuala lumpur', 'SG': 'singapore', 'TH': 'thailand|thai\\b|bangkok|thái lan', 'PH': 'philippines|philippine|filipino|manila',
 'KH': 'cambodia|cambodian|phnom penh|campuchia', 'LA': 'laos|lao\\b|vientiane|lào', 'MM': 'myanmar|burma', 'BD': 'bangladesh',
 'TW': 'taiwan|taiwanese|taipei|đài loan', 'HK': 'hong kong|hồng kông', 'ZA': 'south africa|johannesburg|nam phi', 'NG': 'nigeria|nigerian',
 'KE': 'kenya|kenyan|nairobi', 'ET': 'ethiopia|ethiopian', 'CD': 'congo|kinshasa', 'SD': 'sudan|khartoum', 'IE': 'ireland|irish|dublin',
 'AT': 'austria|austrian|vienna', 'HU': 'hungary|hungarian|budapest|orban', 'RO': 'romania|romanian', 'CZ': 'czech|prague',
 'EU': 'european union|brussels|eurozone|liên minh châu âu', 'UN': 'united nations|liên hợp quốc',
}
_RX = {k: re.compile(r'(?<![a-zà-ỹ])(' + v + r')(?![a-zà-ỹ])', re.I) for k, v in C.items()}


_CS = {'US': re.compile(r'\bU\.?S\.?(?![A-Za-z])'), 'UN': re.compile(r'\bUN\b'), 'EU': re.compile(r'\bEU\b'), 'GB': re.compile(r'\bUK\b')}


def detect(text, limit=3):
    t = ' ' + str(text or '') + ' '
    hits = []
    for k, rx in _CS.items():
        m = rx.search(t)
        if m:
            hits.append((m.start(), k))
    for k, rx in _RX.items():
        m = rx.search(t)
        if m:
            hits.append((m.start(), k))
    hits.sort()
    out = []
    for _, k in hits:
        if k not in out:
            out.append(k)
    return out[:limit]


def flag_emoji(code):
    code = code.upper()
    if code == 'UN':
        return '🇺🇳'
    return ''.join(chr(0x1F1E6 + ord(c) - 65) for c in code if 'A' <= c <= 'Z')
