"""Inglizcha diktor matnini ovozga berishdan oldin tozalash.

Kokoro (va umuman TTS) yilni oddiy son deb o'qiydi: 1980 -> «nineteen HUNDRED eighty».
Inglizchada bu xato, to'g'risi «nineteen eighty». Tomoshabin buni darhol sezadi -
Hyatt videomiz ostida aynan shu haqda izoh yozilgan: «"nineteen hundred eighty" oh, more AI slop».

Shuning uchun diktorga berilayotgan matnda yil, o'nyillik va o'lchovlar oldindan so'z bilan yoziladi.
Ekrandagi yozuvlarga va tavsifga tegilmaydi - faqat AYTILADIGAN matnga.
"""
from __future__ import annotations

import re

BIR = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
       "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
O_N = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
KO_PLIK = {"twenty": "twenties", "thirty": "thirties", "forty": "forties", "fifty": "fifties",
           "sixty": "sixties", "seventy": "seventies", "eighty": "eighties", "ninety": "nineties"}


def _ikki_xona(n: int) -> str:
    if n < 20:
        return BIR[n]
    tens, ones = divmod(n, 10)
    return O_N[tens] + ("-" + BIR[ones] if ones else "")


def yil(n: int) -> str:
    """1980 -> nineteen eighty · 1907 -> nineteen oh seven · 2007 -> two thousand seven."""
    if 2000 <= n <= 2009:
        return "two thousand" + (" " + BIR[n - 2000] if n > 2000 else "")
    yuz, qoldiq = divmod(n, 100)
    if qoldiq == 0:
        return _ikki_xona(yuz) + " hundred"
    if qoldiq < 10:
        return _ikki_xona(yuz) + " oh " + BIR[qoldiq]
    return _ikki_xona(yuz) + " " + _ikki_xona(qoldiq)


def _yil_mos(m: re.Match[str]) -> str:
    return yil(int(m.group(0)))


def _onyillik(m: re.Match[str]) -> str:
    n = int(m.group(1))
    so_z = yil(n)
    oxiri = so_z.rsplit(" ", 1)[-1]
    if oxiri in KO_PLIK:
        return so_z.rsplit(" ", 1)[0] + " " + KO_PLIK[oxiri]
    if oxiri == "hundred":
        return so_z + "s"
    return so_z + "s"


# 1100-2099 oralig'idagi to'rt xonali son - yil deb o'qiladi.
_YIL = re.compile(r"(?<![\d.,$])(1[1-9]\d{2}|20\d{2})(?![\d%])(?![.,]\d)")
_ONYILLIK = re.compile(r"(?<![\d.,$])(1[1-9]\d0|20\d0)s\b")
_VERGUL = re.compile(r"(?<=\d),(?=\d{3}\b)")


def for_narration(text: str) -> str:
    """Diktor matni: yil, o'nyillik va raqam ajratgichlarini to'g'ri aytiladigan shaklga keltiradi."""
    if not text:
        return text
    text = _ONYILLIK.sub(_onyillik, text)     # 1960s -> nineteen sixties
    text = _YIL.sub(_yil_mos, text)           # 1980 -> nineteen eighty
    text = _VERGUL.sub("", text)              # 1,246 -> 1246 (TTS vergulda pauza qilmasin)
    text = re.sub(r"\bNo\.\s*(\d)", r"number \1", text)
    text = re.sub(r"(\d)\s*%", r"\1 percent", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text
