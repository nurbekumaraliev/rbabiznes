"""Matnni OVOZ uchun tayyorlash.

Jarvis o'zbekcha ovoz bilan gapiradi, lekin matnida inglizcha atamalar, qisqartmalar,
havolalar va tasodifiy identifikatorlar bo'ladi. O'zbek ovozi ularni harfma-harf buzib
o'qiydi - «UC_YOUR_CHANNEL_ID_1» ni yigirma to'rt harf qilib sanab chiqadi.

Shuning uchun ovozga berishdan oldin matn tozalanadi:
  - identifikator, havola, fayl yo'li, kod - umumiy so'z bilan almashtiriladi;
  - inglizcha atama - o'zbekcha ma'nosi yoki o'zbekcha talaffuzi bilan;
  - raqam va belgilar - aytib bo'ladigan shaklga.

Yangi atama qo'shish kerak bo'lsa - pastdagi TALAFFUZ lug'atiga bitta qator qo'shiladi.
"""
from __future__ import annotations

import re

# Inglizcha atama -> o'zbekcha aytilishi. Ma'nosi bor bo'lsa TARJIMA afzal:
# «bosilish darajasi» «si-ti-ar» dan ming marta tushunarli.
TALAFFUZ: dict[str, str] = {
    # qisqartmalar
    "AI": "sun'iy intellekt", "API": "interfeys", "CRM": "mijozlar bazasi",
    "CTR": "bosilish darajasi", "ID": "raqam", "URL": "havola", "SMS": "es-em-es",
    "JSON": "fayl", "HTML": "sahifa", "PDF": "pe-de-ef", "CSV": "jadval",
    "KPI": "ko'rsatkich", "SEO": "qidiruv sozlamasi", "TTS": "ovoz",
    "FAQ": "savol-javob", "USD": "dollar", "UZS": "so'm", "VPN": "ve-pe-en",
    "OK": "okey", "YPP": "YouTube sheriklik dasturi",
    # mahsulot nomlari
    "YouTube": "Yutub", "Google": "Gugl", "WhatsApp": "Vatsap", "Claude": "Klod",
    "Python": "Payton", "GitHub": "Gitxab", "Bitrix24": "Bitriks yigirma to'rt",
    "Notion": "Noushn", "ElevenLabs": "Ileven Labs", "Shorts": "shorts",
    "Wikipedia": "Vikipediya", "Excel": "Eksel", "Windows": "Vindovs",
    # ish atamalari
    "lead": "mijoz", "leads": "mijozlar", "deal": "bitim", "deals": "bitimlar",
    "upload": "yuklash", "thumbnail": "muqova", "retention": "ushlab qolish",
    "subscriber": "obunachi", "subscribers": "obunachilar", "views": "ko'rish",
    "dashboard": "boshqaruv paneli", "backup": "zaxira nusxa", "deploy": "joylash",
    "bug": "xato", "update": "yangilash", "preview": "ko'rib chiqish",
    "token": "kalit", "log": "qaydnoma", "logs": "qaydnomalar",
    # o'zbekcha so'zga o'xshab ketadigan, shuning uchun XATO o'qiladigan qisqartmalar
    "IT": "ay-ti", "HR": "eych-ar", "PR": "pi-ar", "OS": "operatsion tizim", "PC": "kompyuter",
    "USB": "yu-es-bi", "GPU": "videokarta", "CPU": "protsessor", "RAM": "operativ xotira",
    "SSD": "disk", "UI": "interfeys", "UX": "qulaylik", "SaaS": "obuna xizmati", "B2B": "bi-tu-bi",
}

# Lug'atda yo'q, butunlay katta harfli qisqartma harflab o'qilsin ("CTA" -> "si-ti-ey"),
# aks holda ovoz uni so'z deb o'qib yuboradi.
HARF = {"A": "ey", "B": "bi", "C": "si", "D": "di", "E": "i", "F": "ef", "G": "ji", "H": "eych",
        "I": "ay", "J": "jey", "K": "key", "L": "el", "M": "em", "N": "en", "O": "ou", "P": "pi",
        "Q": "kyu", "R": "ar", "S": "es", "T": "ti", "U": "yu", "V": "vi", "W": "dabl-yu",
        "X": "eks", "Y": "vay", "Z": "zet"}

_SO_Z = re.compile("|".join(rf"\b{re.escape(k)}\b" for k in sorted(TALAFFUZ, key=len, reverse=True)),
                   re.IGNORECASE)
# Tasodifiy identifikator: ichida ham katta, ham kichik harf yoki raqam bor, uzun so'z.
_ID = re.compile(r"\b(?=[A-Za-z0-9_-]{12,})(?=[A-Za-z0-9_-]*[A-Z])(?=[A-Za-z0-9_-]*[a-z0-9])[A-Za-z0-9_-]+\b")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️←-⇿⬀-⯿]")


def _almashtir(m: re.Match[str]) -> str:
    so_z = m.group(0)
    for k, v in TALAFFUZ.items():
        if k.lower() == so_z.lower():
            return v
    return so_z


_QISQARTMA = re.compile(r"\b[A-Z]{2,5}\b")


def _harflab(m: re.Match[str]) -> str:
    """Noma'lum qisqartmani harf nomlari bilan: CTA -> «si-ti-ey»."""
    return "-".join(HARF.get(ch, ch) for ch in m.group(0))


# ---------------- Raqamlarni o'zbekcha so'z bilan yozish ----------------
# «1 200» ni ovoz «bir ikki nol nol» yoki ruscha o'qib yuborardi. To'g'risi - «bir ming ikki yuz».
BIRLIK = ["nol", "bir", "ikki", "uch", "to'rt", "besh", "olti", "yetti", "sakkiz", "to'qqiz"]
O_NLIK = ["", "o'n", "yigirma", "o'ttiz", "qirq", "ellik", "oltmish", "yetmish", "sakson", "to'qson"]
DARAJA = [("trillion", 10 ** 12), ("milliard", 10 ** 9), ("million", 10 ** 6), ("ming", 10 ** 3)]
O_LCHOV = {"GB": "gigabayt", "MB": "megabayt", "KB": "kilobayt", "TB": "terabayt"}


def _uch_xona(n: int) -> str:
    """0-999 ni so'z bilan."""
    bo_lak = []
    yuz, qoldiq = divmod(n, 100)
    if yuz:
        bo_lak.append("yuz" if yuz == 1 else BIRLIK[yuz] + " yuz")
    o_n, bir = divmod(qoldiq, 10)
    if o_n:
        bo_lak.append(O_NLIK[o_n])
    if bir:
        bo_lak.append(BIRLIK[bir])
    return " ".join(bo_lak)


def son(n: int) -> str:
    """Butun sonni o'zbekcha so'z bilan: 1200 -> «bir ming ikki yuz»."""
    if n < 0:
        return "minus " + son(-n)
    if n == 0:
        return "nol"
    if n >= 10 ** 15:
        return str(n)                      # bunchalik katta son matnda bo'lmaydi
    bo_lak = []
    for nom, qiymat in DARAJA:
        adad, n = divmod(n, qiymat)
        if adad:
            bo_lak.append(_uch_xona(adad) + " " + nom)
    if n:
        bo_lak.append(_uch_xona(n))
    return " ".join(bo_lak)


def _son_mos(m: re.Match[str]) -> str:
    raqam = re.sub(r"[\s,]", "", m.group(0))
    return son(int(raqam)) if raqam.isdigit() and len(raqam) <= 15 else m.group(0)


# Raqam, ichida bo'sh joy yoki vergul ajratgichi bo'lishi mumkin: 1 200 · 1,200 · 1200
_SON = re.compile(r"(?<![\d.,:/-])\d{1,3}(?:[\s,]\d{3})+(?![\d.,:/-])|(?<![\d.,:/-])\d+(?![\d.,:/%-])")


def _butun(matn: str) -> str:
    """«1 200» yoki «1,200» -> so'z bilan."""
    return son(int(re.sub(r"[\s,]", "", matn)))


def _raqam(text: str) -> str:
    text = re.sub(r"(\d+)\.(\d+)\s*%",                                                    # 4.2% -> ... foiz
                  lambda m: son(int(m.group(1))) + " butun " + son(int(m.group(2))) + " foiz", text)
    text = re.sub(r"(\d[\d\s,]*)\s*%", lambda m: _butun(m.group(1)) + " foiz", text)      # 87% -> foiz
    text = re.sub(r"\b(\d{1,2}):(\d{2})\b",                                               # 14:30 · 09:05
                  lambda m: son(int(m.group(1))) + (" nol " if int(m.group(2)) < 10 else " ")
                  + son(int(m.group(2))), text)
    text = re.sub(r"\$\s*(\d[\d\s,]*)", lambda m: _butun(m.group(1)) + " dollar", text)
    text = re.sub(r"\b(\d+)\s*[kK]\b", lambda m: son(int(m.group(1))) + " ming", text)
    text = re.sub(r"\b(\d+)\s*(GB|MB|KB|TB)\b",
                  lambda m: son(int(m.group(1))) + " " + O_LCHOV[m.group(2)], text)
    text = re.sub(r"(\d)\.(\d+)",
                  lambda m: son(int(m.group(1))) + " butun " + son(int(m.group(2))), text)  # 4.2
    text = re.sub(r"\b(\d[\d\s,]*)-([a-zA-Zʻ'‘’]+)",
                  lambda m: _butun(m.group(1)) + " " + m.group(2), text)   # 2026-yilda, 15-noyabr
    text = _SON.sub(_son_mos, text)
    return text


def for_speech(text: str, limit: int = 1200) -> str:
    """Matnni o'zbek ovozi to'g'ri o'qiy oladigan holga keltiradi."""
    text = re.sub(r"```.*?```", " Kod faylda. ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", " havola ", text)
    text = re.sub(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b", " pochta manzili ", text)
    text = re.sub(r"[A-Za-z]:\\[^\s,;)]+", " fayl ", text)
    text = re.sub(r"\b[\w-]+\.(py|md|json|txt|mp4|jpg|png|log)\b", " fayl ", text)
    text = re.sub(r"^\s*\|.*\|\s*$", " ", text, flags=re.M)      # jadval qatorlari
    text = re.sub(r"^\s*[-*+]\s+", " ", text, flags=re.M)        # ro'yxat belgilari
    text = re.sub(r"^\s*#{1,6}\s*", " ", text, flags=re.M)       # sarlavha belgilari
    text = _EMOJI.sub(" ", text)
    text = re.sub(r"\b[Ii][Dd]\s*[:=]\s*[A-Za-z0-9_-]{8,}", " identifikator ", text)
    text = _ID.sub(" identifikator ", text)                      # UCXDQbKi... harfma-harf o'qilmasin
    text = _SO_Z.sub(_almashtir, text)
    text = _raqam(text)                     # avval raqam va o'lchov (16 GB -> «o'n olti gigabayt»)
    text = _QISQARTMA.sub(_harflab, text)   # qolgan notanish qisqartma so'z deb o'qilmasin
    text = re.sub(r"[#*_>~|`]+", " ", text)
    text = re.sub(r"\s*—\s*", ", ", text)                        # tire o'rniga pauza
    text = re.sub(r"\s+", " ", text).strip()
    takror = []                                   # «fayl fayl», «sahifa sahifa» - almashtirishdan keyingi takror
    for so_z in text.split(' '):
        if not takror or takror[-1].lower() != so_z.lower():
            takror.append(so_z)
    text = ' '.join(takror)
    if len(text) > limit:
        cut = text[:limit]
        text = cut[: max(cut.rfind(". "), limit // 2) + 1]
    return text
