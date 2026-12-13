"""Shaxmat maslahatchisi: siz o'ynaysiz (istalgan joyda), yurishlarni aytib borasiz, Qora Shahzoda
sizning navbatingizda eng yaxshi yurishni ovoz bilan aytadi.

Buyruqlar:  shaxmat boshla / men oq / men qora, e2 e4, ot f3, qisqa rokirovka, yurishni qaytar,
            nega?, pozitsiya, qiyinlik past|o'rta|yuqori, shaxmatni tugat.
Dvigatel: stockfish(.exe) topilsa (loyiha papkasi, stockfish/ papkasi yoki PATH) shuni ishlatadi,
topilmasa ichiga yozilgan oddiy dvigatel (zaifroq, lekin internet va qo'shimcha fayl kerak emas).
Eslatma: boshqa odamga qarshi onlayn o'yinda maslahat olish ko'p saytlarda qoidabuzarlik."""
import os
import re
import shutil
import subprocess
import sys
import time

import paths

# ------------------------------------------------------------------ taxta
P, N, B, R, Q, K = 1, 2, 3, 4, 5, 6
LETTER = {P: "", N: "N", B: "B", R: "R", Q: "Q", K: "K"}
FEN_CH = {"p": P, "n": N, "b": B, "r": R, "q": Q, "k": K}
NAME_UZ = {P: "Piyoda", N: "Ot", B: "Fil", R: "Rux", Q: "Farzin", K: "Shoh"}
VALUE = {P: 100, N: 320, B: 330, R: 500, Q: 900, K: 0}
KNIGHT_D = [(1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2)]
KING_D = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]
BISHOP_D = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
ROOK_D = [(1, 0), (-1, 0), (0, 1), (0, -1)]
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
FILES = "abcdefgh"


def sq_name(s: int) -> str:
    return FILES[s % 8] + str(s // 8 + 1)


def sq_idx(name: str) -> int:
    return (int(name[1]) - 1) * 8 + FILES.index(name[0])


class Pos:
    __slots__ = ("b", "turn", "castle", "ep", "half", "full")

    def __init__(self, b, turn, castle, ep, half, full):
        self.b, self.turn, self.castle, self.ep, self.half, self.full = b, turn, castle, ep, half, full

    @staticmethod
    def from_fen(fen: str = START_FEN) -> "Pos":
        parts = fen.split()
        b = [0] * 64
        for r, row in enumerate(parts[0].split("/")):
            f = 0
            for ch in row:
                if ch.isdigit():
                    f += int(ch)
                else:
                    b[(7 - r) * 8 + f] = FEN_CH[ch.lower()] * (1 if ch.isupper() else -1)
                    f += 1
        turn = 1 if parts[1] == "w" else -1
        c = 0
        for ch, bit in (("K", 1), ("Q", 2), ("k", 4), ("q", 8)):
            if ch in parts[2]:
                c |= bit
        ep = -1 if parts[3] == "-" else sq_idx(parts[3])
        return Pos(b, turn, c, ep, int(parts[4]) if len(parts) > 4 else 0, int(parts[5]) if len(parts) > 5 else 1)

    def fen(self) -> str:
        rows = []
        for r in range(7, -1, -1):
            row, empty = "", 0
            for f in range(8):
                v = self.b[r * 8 + f]
                if v == 0:
                    empty += 1
                else:
                    if empty:
                        row += str(empty)
                        empty = 0
                    ch = "pnbrqk"[abs(v) - 1]
                    row += ch.upper() if v > 0 else ch
            if empty:
                row += str(empty)
            rows.append(row)
        c = "".join(ch for ch, bit in (("K", 1), ("Q", 2), ("k", 4), ("q", 8)) if self.castle & bit) or "-"
        ep = "-" if self.ep < 0 else sq_name(self.ep)
        return f"{'/'.join(rows)} {'w' if self.turn == 1 else 'b'} {c} {ep} {self.half} {self.full}"

    def key(self) -> str:
        return " ".join(self.fen().split()[:4])

    # --- hujum tekshiruvi
    def attacked(self, sq: int, by: int) -> bool:
        b = self.b
        r, f = divmod(sq, 8)
        pr = r - by                                   # shu qatordan piyoda hujum qiladi
        if 0 <= pr < 8:
            for df in (-1, 1):
                if 0 <= f + df < 8 and b[pr * 8 + f + df] == P * by:
                    return True
        for dr, df in KNIGHT_D:
            rr, ff = r + dr, f + df
            if 0 <= rr < 8 and 0 <= ff < 8 and b[rr * 8 + ff] == N * by:
                return True
        for dr, df in KING_D:
            rr, ff = r + dr, f + df
            if 0 <= rr < 8 and 0 <= ff < 8 and b[rr * 8 + ff] == K * by:
                return True
        for dirs, kinds in ((BISHOP_D, (B, Q)), (ROOK_D, (R, Q))):
            for dr, df in dirs:
                rr, ff = r + dr, f + df
                while 0 <= rr < 8 and 0 <= ff < 8:
                    v = b[rr * 8 + ff]
                    if v:
                        if v * by > 0 and abs(v) in kinds:
                            return True
                        break
                    rr += dr
                    ff += df
        return False

    def king_sq(self, color: int) -> int:
        return self.b.index(K * color)

    def in_check(self, color=None) -> bool:
        color = self.turn if color is None else color
        return self.attacked(self.king_sq(color), -color)

    # --- yurishlar
    def pseudo(self):
        b, t = self.b, self.turn
        out = []
        for s in range(64):
            v = b[s]
            if v * t <= 0:
                continue
            kind = abs(v)
            r, f = divmod(s, 8)
            if kind == P:
                nr = r + t
                last = 7 if t == 1 else 0
                if 0 <= nr < 8 and b[nr * 8 + f] == 0:
                    if nr == last:
                        out += [(s, nr * 8 + f, p) for p in (Q, R, B, N)]
                    else:
                        out.append((s, nr * 8 + f, 0))
                        if r == (1 if t == 1 else 6) and b[(r + 2 * t) * 8 + f] == 0:
                            out.append((s, (r + 2 * t) * 8 + f, 0))
                for df in (-1, 1):
                    ff = f + df
                    if 0 <= ff < 8 and 0 <= nr < 8:
                        to = nr * 8 + ff
                        if b[to] * t < 0:
                            if nr == last:
                                out += [(s, to, p) for p in (Q, R, B, N)]
                            else:
                                out.append((s, to, 0))
                        elif to == self.ep:
                            out.append((s, to, 0))
            elif kind in (N, K):
                for dr, df in (KNIGHT_D if kind == N else KING_D):
                    rr, ff = r + dr, f + df
                    if 0 <= rr < 8 and 0 <= ff < 8 and b[rr * 8 + ff] * t <= 0:
                        out.append((s, rr * 8 + ff, 0))
                if kind == K:
                    home = 4 if t == 1 else 60
                    if s == home and not self.attacked(s, -t):
                        ks, qs = (1, 2) if t == 1 else (4, 8)
                        if self.castle & ks and b[s + 1] == 0 and b[s + 2] == 0 and b[s + 3] == R * t \
                                and not self.attacked(s + 1, -t) and not self.attacked(s + 2, -t):
                            out.append((s, s + 2, 0))
                        if self.castle & qs and b[s - 1] == 0 and b[s - 2] == 0 and b[s - 3] == 0 \
                                and b[s - 4] == R * t and not self.attacked(s - 1, -t) and not self.attacked(s - 2, -t):
                            out.append((s, s - 2, 0))
            else:
                dirs = BISHOP_D if kind == B else ROOK_D if kind == R else BISHOP_D + ROOK_D
                for dr, df in dirs:
                    rr, ff = r + dr, f + df
                    while 0 <= rr < 8 and 0 <= ff < 8:
                        x = b[rr * 8 + ff]
                        if x * t > 0:
                            break
                        out.append((s, rr * 8 + ff, 0))
                        if x:
                            break
                        rr += dr
                        ff += df
        return out

    def push(self, m) -> "Pos":
        fr, to, promo = m
        b = self.b[:]
        v = b[fr]
        kind = abs(v)
        cap = b[to] != 0
        ep = -1
        if kind == P:
            if to == self.ep and not cap:
                b[to - 8 * self.turn] = 0                       # en passant
                cap = True
            if abs(to - fr) == 16:
                ep = (fr + to) // 2
        b[to] = (promo * self.turn) if promo else v
        b[fr] = 0
        if kind == K and abs(to - fr) == 2:                     # rokirovka
            if to > fr:
                b[fr + 1], b[fr + 3] = b[fr + 3], 0
            else:
                b[fr - 1], b[fr - 4] = b[fr - 4], 0
        c = self.castle
        for s_, mask in ((4, 3), (60, 12), (7, 1), (0, 2), (63, 4), (56, 8)):
            if fr == s_ or to == s_:
                c &= ~mask
        return Pos(b, -self.turn, c, ep, 0 if (kind == P or cap) else self.half + 1,
                   self.full + (1 if self.turn == -1 else 0))

    def legal(self):
        out = []
        me = self.turn
        for m in self.pseudo():
            n = self.push(m)
            if not n.attacked(n.king_sq(me), -me):
                out.append(m)
        return out

    def result(self, seen=None):
        """None | 'mat' | 'pat' | 'durang:<sabab>'"""
        if not self.legal():
            return "mat" if self.in_check() else "pat"
        if self.half >= 100:
            return "durang:50 yurish qoidasi"
        pieces = [abs(v) for v in self.b if v and abs(v) != K]
        if not pieces or (len(pieces) == 1 and pieces[0] in (N, B)):
            return "durang:material yetmaydi"
        if seen and seen.get(self.key(), 0) >= 3:
            return "durang:uch marta takrorlandi"
        return None


# ------------------------------------------------------------------ ichki dvigatel
PST_PAWN = [0, 0, 0, 0, 0, 0, 0, 0, 5, 10, 10, -20, -20, 10, 10, 5, 5, -5, -10, 0, 0, -10, -5, 5, 0, 0, 0, 20, 20, 0, 0, 0,
            5, 5, 10, 25, 25, 10, 5, 5, 10, 10, 20, 30, 30, 20, 10, 10, 50, 50, 50, 50, 50, 50, 50, 50, 0, 0, 0, 0, 0, 0, 0, 0]
PST_KNIGHT = [-50, -40, -30, -30, -30, -30, -40, -50, -40, -20, 0, 5, 5, 0, -20, -40, -30, 5, 10, 15, 15, 10, 5, -30,
              -30, 0, 15, 20, 20, 15, 0, -30, -30, 5, 15, 20, 20, 15, 5, -30, -30, 0, 10, 15, 15, 10, 0, -30,
              -40, -20, 0, 0, 0, 0, -20, -40, -50, -40, -30, -30, -30, -30, -40, -50]
PST_CENTER = [-20, -10, -10, -10, -10, -10, -10, -20, -10, 5, 0, 0, 0, 0, 5, -10, -10, 10, 10, 10, 10, 10, 10, -10,
              -10, 0, 10, 10, 10, 10, 0, -10, -10, 5, 5, 10, 10, 5, 5, -10, -10, 0, 5, 10, 10, 5, 0, -10,
              -10, 0, 0, 0, 0, 0, 0, -10, -20, -10, -10, -10, -10, -10, -10, -20]
PST_KING = [20, 30, 10, 0, 0, 10, 30, 20, 20, 20, 0, 0, 0, 0, 20, 20, -10, -20, -20, -20, -20, -20, -20, -10,
            -20, -30, -30, -40, -40, -30, -30, -20, -30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30,
            -30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30]
MATE = 100000


def evaluate(pos: Pos) -> int:
    """Oq nuqtai nazaridan emas, yurish navbati nuqtai nazaridan baho (santipiyoda)."""
    score = 0
    for s, v in enumerate(pos.b):
        if not v:
            continue
        kind, col = abs(v), 1 if v > 0 else -1
        idx = s if col == 1 else (7 - s // 8) * 8 + s % 8
        val = VALUE[kind]
        if kind == P:
            val += PST_PAWN[idx]
        elif kind == N:
            val += PST_KNIGHT[idx]
        elif kind in (B, Q):
            val += PST_CENTER[idx]
        elif kind == K:
            val += PST_KING[idx]
        score += col * val
    return score * pos.turn


def _order(pos: Pos, moves):
    def key(m):
        fr, to, promo = m
        victim = abs(pos.b[to])
        s = 0
        if victim:
            s += 10 * VALUE[victim] - VALUE[abs(pos.b[fr])] // 10 + 1000
        if promo:
            s += VALUE[promo]
        return -s
    return sorted(moves, key=key)


class _Stop(Exception):
    pass


def _search(pos, depth, alpha, beta, ply, deadline, stats):
    stats[0] += 1
    if stats[0] & 255 == 0 and time.time() > deadline:
        raise _Stop()
    if depth <= 0:
        return _quiesce(pos, alpha, beta, ply, deadline, stats, 4)
    moves = _order(pos, pos.pseudo())
    best, legal_n = -MATE, 0
    me = pos.turn
    for m in moves:
        n = pos.push(m)
        if n.attacked(n.king_sq(me), -me):
            continue
        legal_n += 1
        sc = -_search(n, depth - 1, -beta, -alpha, ply + 1, deadline, stats)
        if sc > best:
            best = sc
        if best > alpha:
            alpha = best
        if alpha >= beta:
            break
    if legal_n == 0:
        return -MATE + ply if pos.in_check() else 0
    return best


def _quiesce(pos, alpha, beta, ply, deadline, stats, left):
    stand = evaluate(pos)
    if left <= 0 or stand >= beta:
        return stand
    alpha = max(alpha, stand)
    me = pos.turn
    caps = [m for m in pos.pseudo() if pos.b[m[1]] or m[2]]
    for m in _order(pos, caps):
        n = pos.push(m)
        if n.attacked(n.king_sq(me), -me):
            continue
        sc = -_quiesce(n, -beta, -alpha, ply + 1, deadline, stats, left - 1)
        if sc >= beta:
            return sc
        alpha = max(alpha, sc)
    return alpha


def builtin_best(pos: Pos, max_depth: int, seconds: float):
    """(yurish, baho santipiyodada yurish qiluvchi uchun) yoki (None, 0)."""
    moves = pos.legal()
    if not moves:
        return None, 0
    deadline = time.time() + seconds
    best_move, best_score = moves[0], 0
    for depth in range(1, max_depth + 1):
        try:
            cur_best, cur_score, alpha = None, -MATE, -MATE
            stats = [0]
            for m in _order(pos, moves):
                n = pos.push(m)
                sc = -_search(n, depth - 1, -MATE, -alpha, 1, deadline, stats)
                if sc > cur_score:
                    cur_best, cur_score = m, sc
                alpha = max(alpha, sc)
            best_move, best_score = cur_best, cur_score
            if abs(best_score) > MATE - 100:
                break
        except _Stop:
            break
    return best_move, best_score


# ------------------------------------------------------------------ Stockfish (bo'lsa)
_sf = None
_sf_checked = False


def find_stockfish():
    names = ("stockfish.exe", "stockfish")
    dirs = [paths.app_dir(), os.path.join(paths.app_dir(), "stockfish"), paths.res_dir(), os.path.join(paths.res_dir(), "stockfish")]
    for d in dirs:
        try:
            for f in sorted(os.listdir(d)):
                if f.lower().startswith("stockfish") and (f.lower().endswith(".exe") or os.name != "nt") and os.path.isfile(os.path.join(d, f)):
                    return os.path.join(d, f)
        except OSError:
            continue
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


def _sf_open():
    global _sf, _sf_checked
    if _sf and _sf.poll() is None:
        return _sf
    if _sf_checked and _sf is None:
        return None
    _sf_checked = True
    path = find_stockfish()
    if not path:
        return None
    try:
        flags = 0x08000000 if sys.platform == "win32" else 0
        _sf = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               text=True, bufsize=1, creationflags=flags)
        _sf.stdin.write("uci\n")
        _sf.stdin.flush()
        while True:
            line = _sf.stdout.readline()
            if not line or line.strip() == "uciok":
                break
        return _sf
    except OSError:
        _sf = None
        return None


def stockfish_best(fen: str, skill: int, movetime_ms: int):
    p = _sf_open()
    if not p:
        return None
    try:
        p.stdin.write(f"setoption name Skill Level value {skill}\nposition fen {fen}\ngo movetime {movetime_ms}\n")
        p.stdin.flush()
        score, deadline = 0, time.time() + movetime_ms / 1000 + 8
        while time.time() < deadline:
            line = p.stdout.readline()
            if not line:
                return None
            if " score " in line and " pv " in line:
                mm = re.search(r"score (cp|mate) (-?\d+)", line)
                if mm:
                    score = int(mm.group(2)) if mm.group(1) == "cp" else (MATE - 100 if int(mm.group(2)) > 0 else -MATE + 100)
            if line.startswith("bestmove"):
                tok = line.split()[1]
                if tok in ("(none)", "0000"):
                    return None
                return (sq_idx(tok[:2]), sq_idx(tok[2:4]), {"q": Q, "r": R, "b": B, "n": N}.get(tok[4:5], 0)), score
    except OSError:
        pass
    return None


# --- ochilish kitobi (ichki dvigatel ochilishda zaif; Stockfish bo'lsa ham o'yin boshida tezroq)
BOOK_LINES = [
    "e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4 g8f6 e1g1 f8e7",
    "e2e4 e7e5 g1f3 b8c6 f1c4 f8c5 c2c3 g8f6 d2d4",
    "e2e4 c7c5 g1f3 d7d6 d2d4 c5d4 f3d4 g8f6 b1c3",
    "e2e4 e7e6 d2d4 d7d5 b1c3 g8f6",
    "e2e4 c7c6 d2d4 d7d5 b1c3 d5e4 c3e4",
    "d2d4 d7d5 c2c4 e7e6 b1c3 g8f6 c1g5",
    "d2d4 g8f6 c2c4 e7e6 b1c3 f8b4",
    "d2d4 d7d5 c2c4 c7c6 g1f3 g8f6",
    "g1f3 d7d5 d2d4 g8f6 c2c4 e7e6",
]
_BOOK = None


def _uci(tok: str):
    return (sq_idx(tok[:2]), sq_idx(tok[2:4]), 0)


def book_move(pos: Pos):
    global _BOOK
    if _BOOK is None:
        _BOOK = {}
        for line in BOOK_LINES:
            p = Pos.from_fen()
            for tok in line.split():
                _BOOK.setdefault(p.key(), tok)
                p = p.push(_uci(tok))
    tok = _BOOK.get(pos.key())
    if tok:
        m = _uci(tok)
        if m in pos.legal():
            return m
    return None


LEVELS = {"past": (2, 1, 150, 0.8), "o'rta": (3, 8, 500, 2.0), "yuqori": (4, 20, 1200, 3.5)}  # depth, skill, ms, sekund


def best_move(pos: Pos, level: str):
    depth, skill, ms, secs = LEVELS.get(level, LEVELS["yuqori"])
    if level != "past" and pos.full <= 6:
        bm = book_move(pos)
        if bm:
            return bm, 20, "ochilish kitobi"
    sf = stockfish_best(pos.fen(), skill, ms)
    if sf:
        return sf[0], sf[1], "stockfish"
    m, sc = builtin_best(pos, depth, secs)
    return m, sc, "ichki"


# ------------------------------------------------------------------ gapirish uchun matn
NUM_UZ = ["", "bir", "ikki", "uch", "to'rt", "besh", "olti", "yetti", "sakkiz"]


def say_sq(s: int) -> str:
    return f"{FILES[s % 8]} {NUM_UZ[s // 8 + 1]}"


def say_move(pos: Pos, m) -> str:
    fr, to, promo = m
    kind = abs(pos.b[fr])
    if kind == K and abs(to - fr) == 2:
        return "qisqa rokirovka" if to > fr else "uzun rokirovka"
    cap = pos.b[to] != 0 or (kind == P and to == pos.ep)
    txt = f"{NAME_UZ[kind]} {say_sq(fr)} dan {say_sq(to)} ga" + (" (olish bilan)" if cap else "")
    if promo:
        txt += f", {NAME_UZ[promo].lower()}ga aylantirib"
    n = pos.push(m)
    if not n.legal():
        txt += ", MAT!" if n.in_check() else ", pat"
    elif n.in_check():
        txt += ", shoh!"
    return txt


# ------------------------------------------------------------------ matndan yurishni tushunish
_NUM_WORDS = {"bir": "1", "ikki": "2", "uch": "3", "to'rt": "4", "tort": "4", "to`rt": "4", "besh": "5", "olti": "6",
              "yetti": "7", "sakkiz": "8", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
              "seven": "7", "eight": "8"}
_LETTER_WORDS = {"ey": "a", "be": "b", "bi": "b", "se": "c", "si": "c", "ce": "c", "de": "d", "di": "d", "ye": "e", "yey": "e",
                 "ef": "f", "ge": "g", "gi": "g", "je": "g", "ha": "h", "he": "h", "eych": "h", "ash": "h"}
_PIECE_WORDS = {"ot": N, "oti": N, "otni": N, "fil": B, "filni": B, "rux": R, "ruh": R, "tura": R, "rukh": R, "farzin": Q,
                "ferz": Q, "vazir": Q, "shoh": K, "shox": K, "piyoda": P, "peshka": P, "piyodani": P}


def _norm(text: str) -> str:
    t = text.lower().replace("’", "'").replace("ʻ", "'").replace("`", "'")
    t = re.sub(r"\b(o|0)\s*-\s*(o|0)\s*-\s*(o|0)\b", " uzun rokirovka ", t)
    t = re.sub(r"\b(o|0)\s*-\s*(o|0)\b", " qisqa rokirovka ", t)
    t = re.sub(r"[,;:.!?]", " ", t)
    t = re.sub(r"[→>–—-]+", " ", t)
    out = []
    for w in t.split():
        out.append(_NUM_WORDS.get(w) or _LETTER_WORDS.get(w) or w)
    return " ".join(out)


_SQ_RE = re.compile(r"(?<![a-z'])([a-h])\s*([1-8])(?!\d)")


def parse_move(pos: Pos, text: str):
    """(yurish, None) yoki (None, xato matni)."""
    t = _norm(text)
    legal = pos.legal()
    if "rokirovka" in t and "uzun" in t:
        cand = [m for m in legal if abs(pos.b[m[0]]) == K and m[1] - m[0] == -2]
    elif "rokirovka" in t:
        cand = [m for m in legal if abs(pos.b[m[0]]) == K and abs(m[1] - m[0]) == 2]
        if "qisqa" in t or "kichik" in t:
            cand = [m for m in cand if m[1] > m[0]]
        if len(cand) > 1:
            return None, "Qaysi rokirovka: qisqa yoki uzun?"
    else:
        cand = None
    if cand is not None:
        return (cand[0], None) if cand else (None, "Hozir rokirovka qilib bo'lmaydi.")
    squares = [sq_idx(a + b) for a, b in _SQ_RE.findall(t)]
    pieces = [_PIECE_WORDS[w] for w in t.split() if w in _PIECE_WORDS]
    piece = pieces[0] if pieces else None
    promo_req = None
    if re.search(r"(aylan|=)", t) and pieces:
        promo_req = pieces[-1]
    if len(squares) >= 2:
        fr, to = squares[0], squares[1]
        ms = [m for m in legal if m[0] == fr and m[1] == to]
        if not ms:
            return None, f"{say_sq(fr)} dan {say_sq(to)} ga yurib bo'lmaydi."
        if len(ms) > 1:
            want = promo_req or (pieces[-1] if len(pieces) >= 1 and piece != P else Q)
            ms = [m for m in ms if m[2] == want] or [m for m in ms if m[2] == Q]
        return ms[0], None
    if len(squares) == 1:
        to = squares[0]
        ms = [m for m in legal if m[1] == to]
        if piece:
            ms = [m for m in ms if abs(pos.b[m[0]]) == piece]
        else:
            pawns = [m for m in ms if abs(pos.b[m[0]]) == P]
            ms = pawns or ms
        if not ms:
            return None, f"{say_sq(to)} ga bunday yurish yo'q."
        ends = {(m[0], m[1]) for m in ms}
        if len(ends) > 1:
            return None, "Aniq emas: qaysi bo'lak? Masalan «e2 e4» deb ayting."
        if len(ms) > 1:
            want = promo_req or Q
            ms = [m for m in ms if m[2] == want] or ms
        return ms[0], None
    return None, "Yurishni tushunmadim. Masalan: «e2 e4» yoki «ot f3»."


# ------------------------------------------------------------------ o'yin holati
game = None


def active() -> bool:
    return game is not None


def looks_like_move(text: str) -> bool:
    t = _norm(text)
    return bool(_SQ_RE.search(t) or "rokirovka" in t)


def _result_text(pos: Pos) -> str:
    r = pos.result(game["seen"] if game else None)
    if not r:
        return ""
    if r == "mat":
        winner = "Oq" if pos.turn == -1 else "Qora"
        return f"Mat! {winner} g'alaba qildi."
    if r == "pat":
        return "Pat: durang."
    return "Durang: " + r.split(":", 1)[1] + "."


def start(color: str = "oq") -> str:
    global game
    me = -1 if color.startswith(("qora", "black")) else 1
    pos = Pos.from_fen()
    game = {"pos": pos, "me": me, "hist": [], "seen": {pos.key(): 1}, "level": "yuqori", "last": None}
    base = f"Shaxmat boshlandi. Siz {'oq' if me == 1 else 'qora'} bilan o'ynaysiz. "
    if me == 1:
        return base + _advise()
    return base + "Raqib yurishini ayting."


def _advise() -> str:
    pos = game["pos"]
    if pos.result(game["seen"]):
        return _result_text(pos)
    m, sc, who = best_move(pos, game["level"])
    if not m:
        return "Yurish topilmadi."
    game["last"] = (pos, m, sc, who)
    return "Yuring: " + say_move(pos, m) + "."


def move(text: str) -> str:
    if not game:
        return "Avval «shaxmat boshla» deng."
    pos = game["pos"]
    m, err = parse_move(pos, text)
    if err:
        return err
    mover = pos.turn
    desc = say_move(pos, m)
    game["hist"].append(pos)
    pos = pos.push(m)
    game["pos"] = pos
    game["seen"][pos.key()] = game["seen"].get(pos.key(), 0) + 1
    over = _result_text(pos)
    if over:
        return over
    if pos.turn == game["me"]:
        return ("Raqib: " + desc + ". " if mover != game["me"] else "") + _advise()
    return ("Qabul qildim." if mover == game["me"] else "Tushundim.") + " Raqib yurishini ayting."


def undo() -> str:
    if not game or not game["hist"]:
        return "Qaytaradigan yurish yo'q."
    cur = game["pos"].key()
    game["seen"][cur] = max(0, game["seen"].get(cur, 1) - 1)
    game["pos"] = game["hist"].pop()
    return "Oxirgi yurish qaytarildi. " + ("Sizning navbat: " + _advise() if game["pos"].turn == game["me"]
                                           else "Raqib yurishini ayting.")


def stop() -> str:
    global game
    game = None
    return "Shaxmat tugatildi."


def set_level(level: str) -> str:
    if not game:
        return "Avval «shaxmat boshla» deng."
    level = level.replace("`", "'").replace("ʻ", "'")
    key = "past" if level.startswith(("past", "oson")) else "yuqori" if level.startswith(("yuqori", "kuchli", "qiyin")) else "o'rta"
    game["level"] = key
    return f"Maslahat darajasi: {key}."


def position() -> str:
    if not game:
        return "O'yin boshlanmagan."
    pos = game["pos"]
    mat = sum(VALUE[abs(v)] * (1 if v > 0 else -1) for v in pos.b if v)
    diff = abs(mat) / 100
    bal = "material teng" if mat == 0 else f"{'oq' if mat > 0 else 'qora'} {diff:g} piyodaga ustun"
    lst = []
    for col, nm in ((1, "Oq"), (-1, "Qora")):
        parts = [f"{NAME_UZ[abs(v)].lower()} {say_sq(s)}" for s, v in enumerate(pos.b) if v * col > 0 and abs(v) != P]
        lst.append(f"{nm}: " + ", ".join(parts[:8]))
    return f"{pos.full}-yurish, navbat: {'oq' if pos.turn == 1 else 'qora'}, {bal}. " + " ".join(lst)


def why() -> str:
    if not game or not game["last"]:
        return "Hali maslahat bermadim."
    pos, m, sc, who = game["last"]
    side = "sizga" if abs(sc) < 30 else "sizga foydali" if sc > 0 else "sizga qiyinroq"
    base = f"Baho: {sc / 100:+.1f} piyoda, pozitsiya {side}. Dvigatel: {who}."
    try:
        import cloud
        prompt = (f"Shaxmat pozitsiyasi (FEN): {pos.fen()}\nDvigatel tavsiyasi: {say_move(pos, m)} "
                  f"({sq_name(m[0])}{sq_name(m[1])}).\nNima uchun bu yurish yaxshi? "
                  "O'zbek tilida, 1-2 qisqa gap bilan tushuntir. Faqat tushuntirishni yoz.")
        out = cloud.generate(prompt, max_tokens=200)
        if out:
            return out.strip() + " " + base
    except Exception:
        pass
    return base
