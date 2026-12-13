import math
import time
import turtle

S = 0.82        # umumiy masshtab
TEZLIK = 0.55   # kichik qiymat = sekinroq chizish
screen = turtle.Screen()
screen.setup(int(1026 * S) + 40, int(853 * S) + 40)
screen.title("Poyezd lokomotivi")
screen.bgcolor("white")
screen.tracer(0)

t = turtle.Turtle()      # asosiy "qalam"
t.hideturtle()
yozuvchi = turtle.Turtle()   # yozuv uchun alohida qalam
yozuvchi.hideturtle()

QADAM = 16 * TEZLIK      # har bir kadrda qalam bosadigan masofa (piksel)
_yigindi = 0.0
QORA = "#12141a"
KOK_FRAME = "#a8c1d7"
TUTUN_CHET = "#6d717c"

def p(x, y):
    """Original rasm koordinatasi (1026x853) -> turtle koordinatasi."""
    return (x - 513) * S, (426 - y) * S

def kadr():
    screen.update()

def yur(nuqtalar, qadam=None):
    """Qalamni nuqtalar bo'ylab silliq yurgizadi va har qadamda ekranni yangilaydi."""
    global _yigindi
    qadam = qadam or QADAM
    for (x1, y1), (x2, y2) in zip(nuqtalar, nuqtalar[1:]):
        a, b = p(x1, y1), p(x2, y2)
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(round(d / qadam)))
        for i in range(1, n + 1):
            f = i / n
            t.goto(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
            _yigindi += d / n
            if _yigindi >= qadam * 0.9:
                kadr()
                _yigindi = 0.0

def silliq(nuqtalar, yopiq=True, k=6):
    """Catmull-Rom spline: nuqtalar orqali silliq egri chiziq nuqtalarini beradi."""
    n = len(nuqtalar)
    chiqish = []
    rng = range(n) if yopiq else range(n - 1)
    for i in rng:
        if yopiq:
            p0, p1, p2, p3 = (nuqtalar[(i - 1) % n], nuqtalar[i],
                              nuqtalar[(i + 1) % n], nuqtalar[(i + 2) % n])
        else:
            p0 = nuqtalar[max(i - 1, 0)]
            p1 = nuqtalar[i]
            p2 = nuqtalar[i + 1]
            p3 = nuqtalar[min(i + 2, n - 1)]
        for j in range(k):
            u = j / k
            u2, u3 = u * u, u * u * u
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * u +
                       (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * u2 +
                       (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * u3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * u +
                       (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * u2 +
                       (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * u3)
            chiqish.append((x, y))
    if not yopiq:
        chiqish.append(nuqtalar[-1])
    return chiqish

def ellips_nuqta(cx, cy, rx, ry, burchak=0, n=48):
    c, s = math.cos(math.radians(burchak)), math.sin(math.radians(burchak))
    out = []
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = rx * math.cos(a), ry * math.sin(a)
        out.append((cx + x * c - y * s, cy + x * s + y * c))
    return out

def yumaloq_tort(x0, y0, x1, y1, r, n=6):
    out = []
    for (cx, cy, a0) in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                         (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return out

def shakl(nuqtalar, rang, chet=QORA, w=3, qadam=None):
    """Bo'yalgan yopiq shakl: avval kontur chiziladi, so'ng bo'yaladi."""
    global _yigindi
    t.penup()
    t.goto(*p(*nuqtalar[0]))
    t.pencolor(chet if chet else rang)
    t.fillcolor(rang)
    t.pensize(w if chet else 1)
    t.pendown()
    t.begin_fill()
    yur(list(nuqtalar) + [nuqtalar[0]], qadam)
    t.end_fill()
    t.penup()
    kadr()
    _yigindi = 0.0

def ellips(cx, cy, rx, ry, rang, chet=QORA, w=3, burchak=0, qadam=None):
    shakl(ellips_nuqta(cx, cy, rx, ry, burchak), rang, chet, w, qadam)

def chiziq(nuqtalar, rang=QORA, w=3, qadam=None):
    """Ochiq chiziq."""
    t.penup()
    t.goto(*p(*nuqtalar[0]))
    t.pencolor(rang)
    t.pensize(w)
    t.pendown()
    yur(list(nuqtalar), qadam)
    t.penup()
    kadr()

def nuqta(x, y, d, rang):
    t.penup()
    t.goto(*p(x, y))
    t.dot(d * S, rang)

def ramka():
    shakl([(20, 20), (1010, 20), (1010, 846), (20, 846)], "white", KOK_FRAME, 3,
          qadam=60)
def relslar():
    def ust(x):
        return 688 - 0.105 * (x - 60)

    def past(x):
        return 758 - 0.158 * (x - 60)

    shakl([(60, ust(60)), (985, ust(985)), (985, past(985)), (60, past(60))],
          "#7b4421", "#3c1f0e", 3, qadam=40)
    shakl([(60, ust(60) + 2), (985, ust(985) + 2), (985, ust(985) + 12),
           (60, ust(60) + 16)], "#b57a45", None, 1, qadam=60)
    x = 70
    while x < 975:
        u = ust(x) + 14 - (x - 60) * 0.004
        chiziq([(x, u + 6 + (x - 60) * 0.0), (x - 16, past(x - 16) - 4)], "#d19a62",
               4, qadam=60)
        x += 52 - (x - 60) * 0.025
    chiziq([(60, past(60) - 12), (985, past(985) - 4)], "#4a2510", 5, qadam=60)
def vagonlar():
    shakl([(871, 440), (940, 452), (978, 460), (988, 468), (990, 478),
           (990, 548), (984, 556), (871, 566)], "#e0301f", QORA, 3)
    shakl([(872, 444), (975, 463), (985, 468), (985, 478), (872, 458)],
          "#c42a1c", None, 1, qadam=40)
    shakl([(871, 560), (990, 551), (990, 568), (871, 580)], "#111419", QORA, 2)
    for x in (896, 921, 946, 970):
        shakl([(x, 468 + (x - 896) * 0.04), (x + 14, 470 + (x - 896) * 0.04),
               (x + 14, 515), (x, 515)], "#7d1b10", "#5a0f08", 2, qadam=30)
    shakl([(690, 400), (780, 420), (871, 440), (871, 566), (690, 560)],
          "#e8301f", QORA, 3)
    shakl([(690, 402), (726, 410), (726, 559), (690, 558)], "#7a0e12", None, 1,
          qadam=40)
    shakl([(692, 404), (871, 442), (871, 458), (692, 420)], "#c42a1c", None, 1,
          qadam=40)
    chiziq([(726, 410), (726, 559)], "#8d1414", 3, qadam=40)
    for i in range(6):
        x = 730 + i * 25.5
        top = 452 + i * 3.0
        shakl([(x, top), (x + 15, top + 2), (x + 15, 504), (x, 504)],
              "#7d1b10", "#5a0f08", 2, qadam=30)
    shakl([(690, 556), (871, 562), (871, 580), (690, 574)], "#111419", QORA, 2)
    chiziq([(871, 440), (871, 566)], "#8d1414", 4, qadam=40)
    for (x, y, r) in [(740, 588, 17), (780, 588, 17), (828, 590, 17),
                      (868, 590, 17), (905, 586, 16), (942, 582, 16),
                      (976, 577, 14)]:
        ellips(x, y, r * 0.85, r, "#232831", QORA, 3, qadam=40)
        ellips(x, y, r * 0.38, r * 0.45, "#b9bfc9", "#59606e", 2, qadam=40)
    for (x, y, rx, ry) in [(692, 616, 20, 8), (793, 602, 22, 7), (867, 594, 17, 6),
                           (925, 588, 16, 6)]:
        ellips(x, y, rx, ry, "#f5f1ea", "#d8d2c8", 1, qadam=40)
def g_ildirak_katta(cx, cy, rx, ry):
    ellips(cx, cy, rx, ry, "#20252f", QORA, 3, qadam=40)
    ellips(cx, cy, rx - 5, ry - 5, "#2a303d", "#c3cad6", 4, qadam=40)
    ellips(cx, cy, rx - 12, ry - 12, "#222733", None, 1, qadam=40)
    chiziq([(cx, cy - ry + 8), (cx, cy + ry - 8)], "#aab2c0", 3, qadam=40)
    chiziq([(cx - rx + 8, cy), (cx + rx - 8, cy)], "#aab2c0", 3, qadam=40)
    ellips(cx, cy, 8, 9, "#b3b8be", "#5d6472", 2, qadam=40)

def lokomotiv():
    shakl([(300, 498), (358, 503), (594, 522), (702, 548), (702, 578), (662, 598),
           (600, 648), (480, 668), (400, 664), (336, 650), (312, 600), (300, 540)],
          "#10151d", QORA, 3)
    shakl([(238, 352), (300, 358), (322, 380), (322, 500), (238, 528)],
          "#1b1f29", QORA, 3)
    shakl([(298, 362), (340, 368), (376, 375), (452, 372), (500, 376), (552, 376),
           (578, 388), (578, 510), (560, 512), (420, 506), (360, 501), (322, 498),
           (300, 470)], "#2c5f9a", QORA, 3)
    shakl([(298, 362), (340, 368), (376, 375), (452, 372), (552, 376), (578, 388),
           (578, 404), (452, 394), (376, 398), (330, 392), (300, 384)],
          "#1b3b63", None, 1)
    shakl([(310, 382), (374, 390), (374, 398), (312, 394)], "#5b99d6", None, 1,
          qadam=40)
    shakl([(322, 402), (380, 399), (470, 412), (562, 432), (562, 443), (470, 426),
           (380, 414), (322, 416)], "#8cbbe4", None, 1)
    shakl([(322, 418), (380, 416), (470, 430), (562, 446), (562, 456), (470, 441),
           (380, 428), (322, 430)], "#4a85c4", None, 1, qadam=40)
    shakl([(322, 482), (578, 494), (578, 510), (560, 512), (420, 506), (360, 501),
           (322, 498)], "#1a3a60", None, 1, qadam=40)
    for x, y0, y1 in [(382, 398, 502), (470, 410, 506), (548, 428, 511)]:
        chiziq([(x, y0), (x, y1)], "#16304f", 3, qadam=40)
    shakl([(374, 334), (376, 372), (446, 372), (448, 334)], "#47516a", QORA, 3)
    shakl([(380, 336), (394, 336), (394, 372), (380, 372)], "#7482a0", None, 1,
          qadam=40)
    shakl([(432, 336), (446, 336), (446, 372), (432, 372)], "#252c3b", None, 1,
          qadam=40)
    ellips(411, 333, 37, 11, "#5b6272", QORA, 3, qadam=40)
    shakl([(452, 374), (458, 352), (500, 344), (545, 348), (570, 362), (640, 372),
           (700, 397), (700, 548), (590, 546), (576, 540), (576, 400), (550, 400),
           (452, 402)], "#1d3350", QORA, 3)
    shakl([(594, 365), (645, 376), (686, 392), (683, 400), (640, 388), (592, 375)],
          "#9fc8e4", None, 1, qadam=40)
    ellips(492, 373, 14, 13, "#aab4c4", "#4a5568", 3, qadam=40)
    ellips(490, 371, 6, 5, "#eef2f8", None, 1, qadam=40)
    shakl([(608, 468), (693, 466), (693, 548), (608, 546)], "#3a80c4", QORA, 3)
    shakl([(610, 470), (691, 468), (691, 486), (610, 488)], "#4d93d6", None, 1,
          qadam=40)
    nuqta(655, 508, 7, "#7db3e6")
    shakl(yumaloq_tort(620, 404, 643, 459, 6, 3), "#a6c6de", QORA, 3, qadam=40)
    shakl(yumaloq_tort(654, 412, 675, 459, 6, 3), "#a6c6de", QORA, 3, qadam=40)
    chiziq([(632, 410), (632, 454)], "#4a6c88", 3, qadam=40)
    chiziq([(665, 418), (665, 454)], "#4a6c88", 3, qadam=40)
    shakl(yumaloq_tort(572, 402, 588, 440, 5, 3), "#e1eaf3", "#44556a", 2, qadam=40)
    chiziq([(334, 553), (356, 509), (592, 523)], "#7d151a", 11, qadam=60)
    chiziq([(334, 553), (356, 509), (592, 523)], "#c4202a", 7, qadam=60)
    shakl([(398, 565), (452, 565), (454, 640), (430, 650), (402, 642)],
          "#3b475d", QORA, 3)
    shakl([(404, 580), (418, 580), (418, 640), (406, 636)], "#6f7d96", None, 1,
          qadam=40)
    ellips(425, 553, 32, 20, "#c9cedb", QORA, 3, qadam=40)
    ellips(418, 549, 15, 9, "#f4f4fa", None, 1, qadam=40)
    ellips(354, 634, 31, 34, "#1b212b", QORA, 3, qadam=40)
    ellips(354, 634, 25, 28, "#2a3340", "#8d9aa4", 3, qadam=40)
    ellips(354, 634, 6, 7, "#b8c0cc", "#4a5260", 2, qadam=40)
    ellips(607, 610, 17, 30, "#1b212b", QORA, 3, qadam=40)
    ellips(607, 610, 11, 22, "#2a3340", "#7e8996", 3, qadam=40)
    ellips(655, 605, 18, 30, "#1b212b", QORA, 3, qadam=40)
    ellips(655, 605, 12, 22, "#2a3340", "#7e8996", 3, qadam=40)
    g_ildirak_katta(491, 607, 30, 52)
    g_ildirak_katta(551, 606, 24, 44)
    chiziq([(446, 607), (580, 605)], QORA, 10, qadam=60)
    chiziq([(446, 607), (580, 605)], "#cdd2dc", 6, qadam=60)
    ellips(491, 607, 6, 7, "#b3b8be", "#5d6472", 2, qadam=40)
    ellips(551, 606, 6, 7, "#b3b8be", "#5d6472", 2, qadam=40)
    shakl([(190, 520), (232, 512), (300, 516), (334, 540), (336, 562), (112, 558),
           (160, 548)], "#262a38", QORA, 3)
    shakl([(312, 498), (326, 498), (330, 546), (318, 546)], "#8e96a4", "#3b4252", 2,
          qadam=40)
    shakl([(104, 568), (112, 558), (160, 556), (330, 560), (336, 570), (334, 604),
           (300, 607), (190, 605), (120, 603), (104, 592)], "#e5231f", QORA, 3)
    shakl([(110, 595), (334, 595), (334, 605), (300, 607), (190, 605), (120, 603)],
          "#b3231a", None, 1, qadam=60)
    ellips(112, 584, 10, 13, "#c1211c", "#7a1010", 2, qadam=40)
    ellips(190, 586, 8, 14, "#f4c9c3", "#a02020", 2, burchak=12, qadam=40)
    ellips(286, 586, 14, 14, "#c8ccd2", "#7a1a1a", 3, qadam=40)
    ellips(286, 584, 6, 6, "#f2f4f8", None, 1, qadam=40)
    shakl([(124, 606), (302, 608), (292, 684), (104, 676)], "#d82820", QORA, 3)
    for i in range(10):
        x = 128 + i * 18.5
        chiziq([(x, 612), (x - 14, 678)], "#5c0a07", 6, qadam=40)
        chiziq([(x + 5, 612), (x - 9, 678)], "#f05a48", 2, qadam=40)
    ellips(238, 438, 75, 88, "#1c2028", "#0b0d12", 4)
    ellips(236, 438, 62, 74, "#363d4c", None, 1, qadam=40)
    ellips(234, 438, 51, 61, "#444c5e", "#2b3140", 3, qadam=40)
    ellips(232, 438, 38, 46, "#3a4153", "#2b3140", 3, qadam=40)
    ellips(230, 438, 27, 33, "#2a3140", None, 1, qadam=40)
    ellips(228, 437, 19, 19, "#6b7487", None, 1, qadam=40)
    ellips(228, 437, 12, 12, "#b9bfc9", None, 1, qadam=40)
    ellips(226, 435, 5, 5, "#eef1f6", None, 1, qadam=40)
    shakl([(264, 278), (324, 278), (331, 352), (257, 352)], "#434b5e", QORA, 3)
    shakl([(268, 282), (286, 282), (284, 346), (262, 346)], "#5f6b84", None, 1,
          qadam=40)
    shakl([(310, 282), (326, 282), (331, 350), (314, 350)], "#232837", None, 1,
          qadam=40)
    shakl([(252, 262), (332, 262), (329, 280), (256, 280)], "#1b1e27", QORA, 3)
    ellips(292, 262, 41, 10, "#2a2d36", QORA, 3, qadam=40)
    ellips(285, 260, 16, 4, "#6a6d72", None, 1, qadam=40)
    ellips(232, 322, 24, 24, "#b97f12", "#2a2112", 4, qadam=40)
    ellips(232, 322, 15, 15, "#e8b01c", None, 1, qadam=40)
    ellips(227, 317, 5, 5, "#fbe27a", None, 1, qadam=40)
    ellips(150, 528, 9, 15, "#b9b52a", "#2f2c10", 3, qadam=40)
    ellips(147, 523, 3, 6, "#f3f08a", None, 1, qadam=40)
TUTUN = [(300, 198, 38), (345, 206, 42), (420, 205, 46), (495, 215, 48),
         (572, 225, 50), (645, 235, 48), (700, 255, 50), (768, 250, 55),
         (302, 196, 37), (370, 158, 37), (445, 137, 34), (530, 138, 50),
         (650, 157, 52), (738, 188, 40), (590, 190, 55), (480, 180, 50),
         (400, 170, 45)]
TUTUN_RANGLAR = ["#7d8491", "#868d9a", "#9097a4", "#9aa0ad", "#a4aab6",
                 "#aeb3bf", "#b8bcc7", "#c0c4cd"]

def tutun():
    pul = 6   # o'sish bosqichlari
    for (x, y, r) in TUTUN:
        for k in range(1, pul + 1):
            nuqta(x, y, 2 * (r + 2) * k / pul, TUTUN_CHET)
            kadr()
    for (x, y, r) in TUTUN:
        for k in range(1, pul + 1):
            nuqta(x, y, 2 * (r - 1) * k / pul, TUTUN_RANGLAR[0])
            kadr()
    for q, rang in enumerate(TUTUN_RANGLAR[1:], start=1):
        s = q * 7
        for (x, y, r) in TUTUN:
            if r - 1 - s * 0.9 > 6:
                nuqta(x, y - s * 0.9, 2 * (r - 1 - s * 0.9), rang)
        kadr()
def yozuv_yozish():
    sarlavha = "Poyezd lokomotivi"
    olcham = int(58 * S)
    try:
        from tkinter import font as tkfont
        kenglik = tkfont.Font(family="Arial", size=-olcham, weight="bold").measure(sarlavha)
    except Exception:
        kenglik = len(sarlavha) * olcham * 0.56
    x0 = -kenglik / 2 + 14 * S
    for i in range(1, len(sarlavha) + 1):
        yozuvchi.clear()
        yozuvchi.penup()
        yozuvchi.goto(x0, (426 - 826) * S)
        yozuvchi.pencolor("#0d1426")
        yozuvchi.write(sarlavha[:i], align="left", font=("Arial", -olcham, "bold"))
        kadr()
        time.sleep(0.06 / TEZLIK)
def main():
    kadr()
    time.sleep(0.4)
    ramka()
    relslar()
    vagonlar()
    lokomotiv()
    tutun()
    yozuv_yozish()
    t.hideturtle()
    kadr()

try:
    main()
    turtle.done()
except (turtle.Terminator, Exception) as xato:
    if "invalid command name" not in str(xato) and not isinstance(xato, turtle.Terminator):
        raise
