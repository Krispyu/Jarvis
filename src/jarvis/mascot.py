"""Пиксельные персонажи для плашки голосового ввода.

Холст 20×20: сам персонаж занимает 16×16 в центре, а рамка по 2 пикселя вокруг —
место для эффектов (звуковые волны, «кометы» загрузки, искры).

Спрайты описаны текстом: буква = цвет из палитры, «.» = прозрачно.
Поверх базовой картинки дорисовываются глаза и рот по состоянию:
  listening  — рот двигается в такт голосу, по бокам расходятся звуковые волны
  processing — глаза бегают, по краю холста бегут три «кометы»
  result     — присел → прыжок → пружинистое приземление, конфетти и искры
  error      — тряска, потом персонаж грустно «поникает», капает капелька пота
Под всеми персонажами — светящийся «пол»: в прыжке пятно сжимается, как тень.

`t` — общее время (для зацикленных анимаций), `since` — сколько секунд прошло
с начала текущего состояния (для разовых: прыжок, тряска).
"""
from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtGui import QColor, QImage

SIZE = 20          # весь холст
OFF = 2            # где начинается персонаж 16×16
SHAKE_S = 0.45     # сколько длится тряска при ошибке
HOP_S = 0.35       # сколько длится прыжок при успехе
CROUCH_S = 0.06    # присед перед прыжком
LAND_S = 0.08      # «пружинка» после приземления
CONFETTI_S = 0.7   # сколько летит конфетти
Pixels = dict[tuple[int, int], QColor]

OUTLINE = QColor("#0E0E12")

# ------------------------------------------------------------------ мелкие помощники


def mouth_level(level: float) -> int:
    """0 — рот закрыт, 1 — приоткрыт, 2 — открыт широко."""
    return 0 if level < 0.12 else 1 if level < 0.4 else 2


def expression(state: str, t: float) -> str:
    if state == "error":
        return "x"
    if state == "result":
        return "happy"
    if state == "processing":
        return "look_l" if int(t * 3) % 2 == 0 else "look_r"
    return "blink" if (t % 3.2) < 0.13 else "normal"


def _with_alpha(color: QColor, a: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


def _grid(rows: list[str], palette: dict[str, QColor]) -> Pixels:
    return {(x, y): palette[ch] for y, row in enumerate(rows) for x, ch in enumerate(row) if ch != "."}


def _put(px: Pixels, points, color: QColor) -> None:
    for p in points:
        px[p] = color


def _blend(px: Pixels, pos: tuple[int, int], color: QColor) -> None:
    """Полупрозрачный пиксель кладём поверх уже нарисованного, а не вместо него."""
    under = px.get(pos)
    a = color.alphaF()
    if under is None or a >= 1.0:
        px[pos] = QColor(color)
        return
    px[pos] = QColor(round(under.red() * (1 - a) + color.red() * a),
                     round(under.green() * (1 - a) + color.green() * a),
                     round(under.blue() * (1 - a) + color.blue() * a),
                     max(under.alpha(), color.alpha()))


def _eyes(expr: str, left: int, right: int, top: int, w: int = 2, h: int = 2) -> list:
    """Точки глаз. left/right — x левого края каждого глаза, top — верхняя строка."""
    if expr == "happy":   # ^ ^
        cl, cr = left + w // 2, right + w // 2
        return [(cl - 1, top + 1), (cl, top), (cl + 1, top + 1), (cr - 1, top + 1), (cr, top), (cr + 1, top + 1)]
    if expr == "x":       # x x
        pts = []
        for cx in (left + w // 2, right + w // 2):
            pts += [(cx - 1, top), (cx + 1, top), (cx, top + 1), (cx - 1, top + 2), (cx + 1, top + 2)]
        return pts
    shift = -1 if expr == "look_l" else 1 if expr == "look_r" else 0
    rows = range(top + h - 1, top + h) if expr == "blink" else range(top, top + h)
    return [(x + shift, y) for ex in (left, right) for x in range(ex, ex + w) for y in rows]


# ------------------------------------------------------------------ движение всего тела


def motion(name: str, state: str, level: float, t: float, since: float) -> tuple[int, int]:
    """Сдвиг персонажа целиком: тряска, прыжок, покачивание."""
    if state == "error":
        if since < SHAKE_S:
            return (-1 if int(since / 0.05) % 2 == 0 else 1), 0
        return 0, 1                                      # поник
    dy = 0
    if name == "mage":                                   # чародей всегда чуть парит
        dy = round(math.sin(t * 2.2))
    if state == "result" and since < CROUCH_S + HOP_S + LAND_S:
        if since < CROUCH_S:
            dy += 1                                      # присел, набирая силы
        elif since < CROUCH_S + HOP_S:
            dy -= round(2 * math.sin(math.pi * (since - CROUCH_S) / HOP_S))
        else:
            dy += 1                                      # пружинит после приземления
    elif state == "listening" and level > 0.35 and math.sin(t * 12) > 0:
        dy -= 1                                          # кивает в такт голосу
    return 0, dy


# ------------------------------------------------------------------ эффекты по краям холста


def _perimeter() -> list[tuple[int, int]]:
    n = SIZE - 1
    return ([(x, 0) for x in range(n)] + [(n, y) for y in range(n)]
            + [(x, n) for x in range(n, 0, -1)] + [(0, y) for y in range(n, 0, -1)])


PERIMETER = _perimeter()


def fx_waves(px: Pixels, level: float, t: float, accent: QColor) -> None:
    """Звуковые волны «(( ))» по бокам — тем ярче, чем громче говоришь."""
    if level < 0.12:
        return
    strength = min(1.0, level * 1.6)
    for i, half in enumerate((1, 2)):
        a = strength * (0.5 + 0.5 * math.sin(t * 10 - i * 1.4))
        if a < 0.15:
            continue
        c = _with_alpha(accent, a)
        for y in range(10 - half, 11 + half):
            _blend(px, (OFF + 16 + i, y), c)    # справа
            _blend(px, (OFF - 1 - i, y), c)     # слева


def fx_orbit(px: Pixels, t: float, accent: QColor) -> None:
    """Три «кометы» с хвостами бегут по краю холста — как спиннер загрузки."""
    n = len(PERIMETER)
    head = int(t * 32)
    for k in range(3):
        for tail in range(4):
            _blend(px, PERIMETER[(head + k * n // 3 - tail) % n], _with_alpha(accent, 1.0 - tail * 0.24))


SPARKS = ((1, 3, 0.0), (17, 1, 0.12), (18, 14, 0.24), (2, 17, 0.06))


def fx_sparkles(px: Pixels, t: float, since: float, accent: QColor) -> None:
    """Искры: вспышка в момент успеха, потом изредка мерцают."""
    arm_color = accent.lighter(150)
    for x, y, delay in SPARKS:
        age = since - delay
        if age < 0:
            continue
        phase = age / 0.6 if age < 0.6 else ((t + delay * 7) % 1.8) / 0.6
        if phase >= 1:
            continue
        _blend(px, (x, y), _with_alpha(QColor("#FFFFFF"), 1 - phase * 0.5))
        if phase < 0.55:  # большая звёздочка «+», потом гаснет до точки
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                _blend(px, (x + dx, y + dy), _with_alpha(arm_color, 1 - phase))


def fx_floor(px: Pixels, dy: int, accent: QColor) -> None:
    """Светящееся пятно «пола» под персонажем. Чем выше прыжок, тем оно меньше и бледнее."""
    lift = max(0, -dy)
    half = 4.5 - lift
    base = 0.32 - 0.07 * lift
    for x in range(SIZE):
        a = base * (1 - abs(x - 9.5) / half)
        if a > 0.03 and (x, SIZE - 2) not in px:
            px[(x, SIZE - 2)] = _with_alpha(accent, a)


def confetti(age: float) -> list[tuple[float, float, float]]:
    """Конфетти в момент успеха: (x, y, прозрачность) — разлетаются и падают под «гравитацией»."""
    if age >= CONFETTI_S:
        return []
    out = []
    for i in range(10):
        ang = -math.pi / 2 + (i - 4.5) * 0.36          # веером вверх
        speed = 20 + (i % 3) * 5
        x = 9.5 + math.cos(ang) * speed * age
        y = 8 + math.sin(ang) * speed * age + 32 * age * age
        out.append((x, y, 1 - age / CONFETTI_S))
    return out


def fx_confetti(px: Pixels, since: float, accent: QColor) -> None:
    colors = (accent.lighter(140), QColor("#FFFFFF"), QColor("#FFD36B"))
    for i, (x, y, a) in enumerate(confetti(since)):
        pos = (round(x), round(y))
        if 0 <= pos[0] < SIZE and 0 <= pos[1] < SIZE - 2:   # нижние ряды — для «пола»
            _blend(px, pos, _with_alpha(colors[i % 3], a))


def fx_sweat(px: Pixels, t: float, dx: int, dy: int) -> None:
    """Капелька пота медленно стекает у виска — персонаж расстроен."""
    k = int(t * 6) % 5
    _blend(px, (OFF + 14 + dx, OFF + 2 + k + dy), _with_alpha(QColor("#7FD3FF"), 1 - k * 0.15))
    if k < 4:
        _blend(px, (OFF + 14 + dx, OFF + 1 + k + dy), _with_alpha(QColor("#D8F3FF"), 0.6))


# ------------------------------------------------------------------ робот

ROBOT = [
    ".......AA.......",
    ".......WD.......",
    "...KKKKKKKKKK...",
    "..KWWWWGGGGGHK..",
    ".KWHBBBBBBBBHGK.",
    "KKGBSSSSSSSSBDKK",
    "HAWSSSSSSSSSSGAH",
    "DAGSSSSSSSSSSGAD",
    "DKGSSSSSSSSSSGKD",
    ".KHSSSSSSSSSSDK.",
    ".KHGNNNNNNNNHDK.",
    "..KHHGGGGGGDDK..",
    "...KKKDHHDKKK...",
    "..KGGKWWGGKGGK..",
    "..KHDHGAAHDDDK..",
    "...KKDDHHDDKK...",
]
ROBOT_SCREEN_ROWS = range(5, 10)


def _robot(state: str, level: float, t: float, since: float, accent: QColor) -> Pixels:
    glow = QColor("#5CE1FF")
    talking_flash = state == "listening" and level > 0.12 and math.sin(t * 22) > 0
    antenna = accent.lighter(160) if talking_flash else accent   # антенна мигает, когда говоришь
    px = _grid(ROBOT, {"K": OUTLINE, "W": QColor("#F0FDFF"), "G": QColor("#B3D3EB"),
                       "H": QColor("#7791B8"), "D": QColor("#425278"), "B": QColor("#2C4974"),
                       "N": QColor("#16304A"), "S": QColor("#0F192E"), "A": accent})
    px[7, 0] = antenna
    px[3 + int(t * 7) % 10, 3] = QColor("#FFFFFF")
    if talking_flash and level > 0.5:
        _put(px, [(7, -1), (8, -1)], _with_alpha(QColor("#FFF3A0"), 0.8))   # искрит от громкости

    scan = ROBOT_SCREEN_ROWS[int(t * 7) % len(ROBOT_SCREEN_ROWS)]        # бегущая строка развёртки
    _put(px, [(x, scan) for x in range(4, 12)], QColor("#193459"))

    expr = expression(state, t)
    eyes = _eyes(expr, 5, 9, 5)
    _put(px, eyes, glow)
    if expr in ("normal", "look_l", "look_r"):
        _put(px, [eyes[0], eyes[4]], QColor("#D4FFFF"))
    if state == "listening":   # рот-эквалайзер: столбики прыгают в такт голосу
        for i, x in enumerate(range(5, 11)):
            wave = 0.55 + 0.45 * math.sin(t * 14 + i * 1.3)
            h = min(3, 1 + round(level * 2.8 * wave))
            _put(px, [(x, 9 - k) for k in range(h)], glow)
            if h > 1:
                px[x, 10 - h] = accent.lighter(145)
    elif state == "processing":  # полоска загрузки заполняется
        filled = int(t * 7) % 7
        _put(px, [(x, 9) for x in range(5, 11)], QColor("#2C3A4F"))
        _put(px, [(5 + k, 9) for k in range(filled)], glow)
    elif state == "result":
        _put(px, [(5, 8), (10, 8), (6, 9), (7, 9), (8, 9), (9, 9)], glow)
    else:
        _put(px, [(6, 8), (7, 8), (8, 8), (9, 8), (5, 9), (10, 9)], glow)

    if state == "error" and since < SHAKE_S and int(since * 20) % 2:     # помехи на экране
        for y in (5, 8):
            row = {x: px[(x, y)] for x in range(3, 13)}
            for x in range(3, 13):
                px[(x, y)] = row[x - 1] if x > 3 else row[12]
    return px


# ------------------------------------------------------------------ чародей

MAGE = [
    "..KKKKKK........",
    ".KWWVVPPK.......",
    ".KVKHVVPQK......",
    ".LKHVPPPPK......",
    "..KVPBLLPQK.....",
    ".KHVBLDDLQK.....",
    ".KVBDDDDDLK.....",
    "KHPDDDDDDDQK....",
    "KVPDDDDDDDQK....",
    "KVPDDDDDDDQK....",
    "KQVPDDDDDQPK....",
    ".KQVBDDDQPK.....",
    "..KVVLLVPK..KHK.",
    ".KHVPBAQLQKKVPK.",
    "KVPLQGLGQPPLQK..",
    "KPLQGQPQGQQKK...",
]


def _mage(state: str, level: float, t: float, since: float, accent: QColor) -> Pixels:
    gold = QColor("#FFCE65")
    px = _grid(MAGE, {"K": OUTLINE, "P": QColor("#6440B5"), "Q": QColor("#352268"),
                      "D": QColor("#110D29"), "L": gold, "G": QColor("#B57347"),
                      "V": QColor("#9763ED"), "H": QColor("#C498FF"), "W": QColor("#E5D2FF"),
                      "A": accent, "B": QColor("#47307A")})
    # Бубенчик отстаёт от движения колпака.
    px[1 + round(0.7 * math.sin(t * 3)), 4] = gold.lighter(140)
    expr = expression(state, t)

    # глаза горят в тени капюшона цветом состояния; громче голос — ярче глаза
    eye = accent.lighter(100 + int(60 * min(1.0, level * 1.5))) if state == "listening" else accent
    if expr in ("happy", "x"):
        _put(px, _eyes(expr, 3, 7, 7), eye)
    elif expr != "blink":
        _put(px, _eyes(expr, 3, 7, 8, h=1), eye)
        _put(px, _eyes(expr, 3, 7, 7, h=1), eye.lighter(140))

    mouth = accent.darker(125)
    if state == "listening":
        lvl = mouth_level(level)
        if lvl == 1:
            _put(px, [(5, 10), (6, 10)], mouth)
        elif lvl == 2:
            _put(px, [(4, 10), (5, 10), (6, 10), (7, 10), (5, 11), (6, 11)], mouth)
    elif state == "result":
        _put(px, [(4, 10), (5, 11), (6, 11), (7, 10)], mouth)
    elif state == "error":
        _put(px, [(4, 11), (5, 10), (6, 10), (7, 11)], mouth)

    # магическая сфера парит рядом, со своим ритмом
    oy = round(math.sin(t * 3 + 1.0))
    core = accent
    if state == "error":
        core = accent.darker(220) if since >= SHAKE_S or int(since * 20) % 2 else accent  # гаснет, мигая
    halo_a = 0.25 + 0.35 * (0.5 + 0.5 * math.sin(t * 5))
    if state == "listening":
        halo_a = 0.25 + 0.7 * min(1.0, level * 1.4)
    elif state == "error" and since >= SHAKE_S:
        halo_a = 0.0
    if halo_a > 0:
        for x, y in ((12, 9), (12, 10), (15, 9), (15, 10), (13, 8), (14, 8), (13, 11), (14, 11)):
            _blend(px, (x, y + oy), _with_alpha(accent, halo_a))
    _put(px, [(13, 9 + oy), (14, 9 + oy), (13, 10 + oy), (14, 10 + oy)], core)
    if state != "error":
        _put(px, [(13, 9 + oy)], core.lighter(170))       # блик

    if state == "listening" and level > 0.3:              # из сферы поднимаются искорки
        k = int(t * 8) % 4
        _blend(px, (13 + (int(t * 8) // 4) % 2, 7 - k + oy), _with_alpha(accent.lighter(150), 1 - k * 0.25))
    elif state == "processing":                           # руна кружит вокруг сферы
        ring = ((13, 7), (15, 8), (16, 10), (15, 12), (13, 12), (11, 11), (11, 8))
        rx, ry = ring[int(t * 12) % len(ring)]
        _put(px, [(rx, ry + oy)], accent.lighter(160))
    return px


# ------------------------------------------------------------------ вампирша

VAMPIRE = [
    "....KKKKKKKK....",
    "..KKhhhhHHhhKK..",
    ".KhhWWWhhhhHHHK.",
    "KHWWhhhHhHhhhHHK",
    "KhHhhhHHHHHHhRRB",
    "KHHHHHHttHHHRLBR",
    "KHHtHtHSSHHtHRRH",
    "htHSSStSSStSSHth",
    "KHtSSSSSSSSSStHK",
    "KHHtSSSSSSSStHHK",
    "BhHHtSSSSSStHHhB",
    "KBRHHtSSSStHHRBK",
    ".KBRKKttttKKRBK.",
    "..KCRRKSSKRRCK..",
    ".KhCHCRBBRCHChK.",
    ".KCHHCLARLCHHCK.",
]


def _vampire(state: str, level: float, t: float, since: float, accent: QColor) -> Pixels:
    px = _grid(VAMPIRE, {"K": OUTLINE, "H": QColor("#392145"), "h": QColor("#61376B"),
                         "S": QColor("#FFE6EC"), "R": QColor("#B51746"), "C": QColor("#210F2D"),
                         "B": QColor("#FF4367"), "W": QColor("#A0609A"), "t": QColor("#E8A6BC"),
                         "L": QColor("#FFDA86"), "A": accent})
    # Роза на виске и блики на лакированных прядях.
    px[13, 5] = accent.lighter(145) if math.sin(t * 4) > 0 else QColor("#FF8794")
    px[2 + round(math.sin(t * 3)), 3] = QColor("#EEA4C0")
    mouth, fang, tongue = QColor("#5A0F1E"), QColor("#FFFFFF"), QColor("#E86A7A")
    blush = QColor("#F59AB0")
    expr = expression(state, t)

    # глаза светятся цветом состояния, с бликом
    if expr in ("happy", "x"):
        _put(px, _eyes(expr, 4, 10, 7), accent.darker(165))
    elif expr == "blink":
        _put(px, [(4, 8), (5, 8), (10, 8), (11, 8)], OUTLINE)
    else:
        eyes = _eyes(expr, 4, 10, 7)
        for i, x in enumerate((eyes[0][0], eyes[4][0])):
            _put(px, [(x, 6), (x + 1, 6), (x + (2 if i else -1), 6)], OUTLINE)
        _put(px, eyes, accent)
        _put(px, [eyes[2], eyes[6]], OUTLINE)
        _put(px, [eyes[0], eyes[4]], accent.lighter(150))

    if state == "listening":
        lvl = mouth_level(level)
        if lvl == 0:                                          # :3 — один клычок торчит
            _put(px, [(7, 10), (8, 10)], mouth)
            _put(px, [(8, 11)], fang)
        else:
            _put(px, [(x, 10) for x in range(6, 10)], mouth)
            _put(px, [(6, 10), (9, 10)], fang)                # клыки по краям рта
            if lvl == 2:
                _put(px, [(7, 11), (8, 11)], tongue)
        if level > 0.4:
            _put(px, [(3, 9), (12, 9)], blush)
    elif state == "processing":
        _put(px, [(7, 10), (8, 10)], mouth)
        _put(px, [(8, 11)], fang)
    elif state == "result":
        _put(px, [(6, 10), (7, 11), (8, 11), (9, 10)], mouth)
        _put(px, [(7, 10)], fang)
        _put(px, [(3, 9), (4, 9), (11, 9), (12, 9)], blush)    # смущённый румянец
    else:
        _put(px, [(6, 11), (7, 10), (8, 10), (9, 11)], mouth)

    if state == "processing":                                  # летучая мышка кружит над головой
        k = int(t * 6) % 4
        bx = (2, 6, 10, 6)[k]
        wings = [(bx - 1, -1), (bx + 1, -1)] if int(t * 12) % 2 else [(bx - 1, 0), (bx + 1, 0)]
        _put(px, [(bx, 0)] + wings, accent.darker(200))
    return px


# ------------------------------------------------------------------ охотник

HUNTER = [
    "....KKKKKK......",
    "...KHHTTVTK.....",
    "...KHTTTTVK.....",
    "...KGBBBBGK.....",
    ".KKHTTTTTVVKK...",
    "KHHHTTTTTTTVVK..",
    ".KKKDDDDDDKKK...",
    "..KDDDDDDDDK....",
    "..KFFRRRRRrK....",
    ".KRRRRrrrRRFK...",
    ".KHHrRRRrCHTK...",
    ".KTCcrRrCBCTK...",
    ".KBCGcKcGCCBK...",
    ".KcCHBBBGTCcK...",
    ".KCTCcKcCCTCK...",
    ".KHVK..KKKVVK...",
]
SLASH_ARC = ((0, 6), (1, 3), (3, 1), (6, -1), (9, -1), (12, 0), (14, 2), (15, 5))
SLASH_S = 0.3


def _sword(px: Pixels, pose: str, t: float, accent: QColor) -> None:
    blade, guard, hilt = QColor("#D7DEE8"), QColor("#C9A227"), QColor("#5A3A1E")
    if pose == "up":           # клинок поднят, по нему бежит блик
        _put(px, [(0, y) for y in range(2, 8)], blade)
        _put(px, [(-1, 8), (0, 8), (1, 8)], guard)
        _put(px, [(0, 9)], hilt)
        _put(px, [(0, 2 + int(t * 10) % 6)], accent.lighter(170))
    elif pose == "drop":       # опущен и завалился остриём в землю
        _put(px, [(1, 11), (0, 12), (0, 13), (-1, 14), (-1, 15)], blade.darker(140))
        _put(px, [(1, 10), (2, 11)], guard.darker(130))
    else:                      # в руке, остриём вниз
        _put(px, [(-1, 10), (0, 10), (1, 10)], guard)
        _put(px, [(0, y) for y in range(11, 16)], blade)


def _hunter(state: str, level: float, t: float, since: float, accent: QColor) -> Pixels:
    """Охотник на вампиров: шляпа с широкими полями, горящие глаза, алый шарф и клинок."""
    scarf, scarf_dark = QColor("#E52B43"), QColor("#931639")
    px = _grid(HUNTER, {"K": OUTLINE, "T": QColor("#554461"), "B": QColor("#CF8643"),
                        "D": QColor("#151224"), "R": scarf, "r": scarf_dark,
                        "C": QColor("#394461"), "c": QColor("#232338"), "V": QColor("#30293E"),
                        "H": QColor("#89718B"), "G": QColor("#FFDB77"), "F": QColor("#FF755C")})
    # Перо в шляпе гнётся на ветру.
    bend = int(math.sin(t * 5) > 0)
    _put(px, [(10, 3), (11, 2), (12, 1 + bend), (13, bend)], scarf)
    _put(px, [(12, 2 + bend), (13, 1 + bend)], scarf_dark)
    px[10, 3] = accent
    expr = expression(state, t)

    # глаза горят в тени шляпы; громче голос — ярче
    eye = accent.lighter(100 + int(60 * min(1.0, level * 1.5))) if state == "listening" else accent
    if expr in ("happy", "x"):
        _put(px, _eyes(expr, 4, 8, 6), eye.lighter(145))
    elif expr != "blink":
        _put(px, _eyes(expr, 4, 8, 7, h=1), eye)

    # шарф закрывает рот — когда говоришь, по ткани бежит рябь
    if state == "listening" and level > 0.12:
        for x in range(3, 11):
            if math.sin(t * 18 + x * 1.2) > 0.6 - level:
                _put(px, [(x, 8)], scarf.lighter(130))

    # хвост шарфа треплет ветер (сильнее, когда говоришь громко или прыгаешь)
    wind = 1.0 + (1.2 * level if state == "listening" else 0) + (1.0 if state == "result" else 0)
    if state == "error" and since >= SHAKE_S:
        wind = 0.25                                         # поник — и шарф обвис
    for k in range(1, 5):
        wy = 9 + round(math.sin(t * 7 * wind - k * 1.1) * min(2, k * 0.6 * wind))
        if state == "error" and since >= SHAKE_S:
            wy = 9 + k                                      # просто свисает вниз
        _put(px, [(12 + k, wy)], scarf if k < 3 else scarf_dark)
        if k < 3:
            _put(px, [(12 + k, wy + 1)], scarf_dark)

    if state == "processing":
        _sword(px, "up", t, accent)
    elif state == "result":
        _sword(px, "up", t, accent)
        if since < SLASH_S + 0.12:                         # взмах: светящаяся дуга над головой
            head = int(since / SLASH_S * (len(SLASH_ARC) - 1))
            for tail in range(4):
                i = min(head, len(SLASH_ARC) - 1) - tail
                if 0 <= i:
                    _blend(px, SLASH_ARC[i], _with_alpha(QColor("#FFFFFF") if tail == 0 else accent.lighter(150),
                                                         1 - tail * 0.25))
    elif state == "error":
        _sword(px, "drop" if since >= SHAKE_S else "down", t, accent)
    else:
        _sword(px, "down", t, accent)
    return px


# ------------------------------------------------------------------ безголовый рыцарь

# По кадру пользователя. У этого героя два пикселя по каждой оси на одну
# клетку эффектов, чтобы звезда в дыму читалась в плашке размером 40×40.
_BEHEADED = {ch: QColor(rgb) for ch, rgb in {
    "K": "#100F23", "D": "#18213B", "B": "#264063", "T": "#397294",
    "A": "#76DDE4", "W": "#DCFCF7", "R": "#A31B35", "r": "#641535",
    "S": "#E63740", "H": "#FF6A48", "L": "#FBC295", "P": "#C38478",
    "V": "#774461", "M": "#44304C", "G": "#FFAD4B",
}.items()}

# Торс, наплечники, обмотки рук и ремни. Ноги и ткань рисуются отдельно.
_JACKET = _grid([
    "........rRrrrR...KK.....",
    "......rSSSRRRRrrKBDK....",
    ".....KARSSSSRRrKDTBK....",
    "....KWTtrRRrrrDBTBBK....",
    "....KTBTTTBBBDDBDBDDK...",
    "...KDDRBBDDDrKKKDKKKK...",
    "...KBDKrrRRrK...KTAK....",
    "...KTAKDBBBBK....KATK...",
    "..KAWKSSSRRRrK...KWAK...",
    "..KTBKrrrMrrrRK...KTBK..",
    "..KLPMMGMMMMMGK...KLLK..",
    ".KATKRRRRrrrMMMK...KATK.",
    ".KBDKrSSSRrrKKKK...KWDK.",
    ".KWTKRRRRrDK........KTK.",
    "..KAK...............KDK.",
    "...K.................K..",
], {**_BEHEADED, "t": QColor("#4D9FB6")})

_LEGS = _grid([
    "......KPPVKKPVK.........",
    "......KLPVKKPLPK........",
    ".....KLLPVK.KPLPK.......",
    ".....KLLPVK.KLLLPK......",
    ".....KLLPK...KLLLPK.....",
    "....KPLLPK...KLLLPVK....",
    "....KLLLPK....KLLLPK....",
    "...KLLLLPK....KPLLLPK...",
    "...KPPPVK......KVPPVK...",
    "....KBDK........KBDK....",
    "....KTDK........KTBDK...",
    "..KDDDDK........KDDDDK..",
], _BEHEADED)

_COAT = _grid([
    ".RSSSRrr",
    ".RSSRrrr",
    "rRSSRrrK",
    "rRSRRrrK",
    "rRRRRrrK",
    "rRRRrrr.",
    "rRRrrrK.",
    ".rrrKK..",
], _BEHEADED)


def _headless(state: str, level: float, t: float, since: float, accent: QColor) -> Pixels:
    frame = int(t * 9)
    low = state == "error" and since >= SHAKE_S
    power = level if state == "listening" else 0
    pulse = (math.sin(t * 5.2) + 1) / 2
    lift = int(not low and (power > 0.55 or pulse > 0.85))
    px = {(x + 4, y + 20): c for (x, y), c in _LEGS.items()}
    for (x, y), c in _COAT.items():
        sway = round((y / 7) * (1 + power) * math.sin(t * 5 - y / 3))
        px[x + 9 + sway, 19 + y] = c
    for (x, y), c in _JACKET.items():
        px[x + 4, y + 8 - lift] = c

    # Дым постепенно смещается вправо и рассеивается. Края подсвечены,
    # чтобы силуэт оставался виден и на тёмно-бордовом фоне.
    cx, cy = 14, 5 - lift + int(low)
    soot = QColor("#081125")
    rim = QColor("#375373")
    for j, width in enumerate((2, 3, 4, 4, 4, 4, 3, 3, 2)):
        if low and j < 3:
            continue
        drift = round((8 - j) * (0.32 + 0.22 * math.sin(frame * 0.69 + j * 0.7)))
        for i in range(-width, width + 1):
            edge = abs(i) == width
            a = (0.36 if edge else 0.98) * min(1.0, (j + 1) / 3)
            px[cx + i + drift, cy + j - 5] = _with_alpha(rim if edge else soot, a)
    for k in range(3):
        age = (frame + k * 3) % 8
        side = 1 if k % 2 else -1
        px[cx + side * (4 + k) + age // 2, cy + 2 - age] = _with_alpha(rim, (8 - age) / 12)

    # Четыре луча с длинной вертикалью и белым центром.
    if state == "processing":
        cx += round(math.sin(t * 5))
    flash = state == "result" and since < HOP_S
    intensity = 0.24 if low else min(1.0, 0.52 + pulse * 0.24 + power * 0.6 + flash)
    for x in range(-3, 4):
        for y in range(-3, 5):
            a = intensity * (1 - math.hypot(x, y * 0.8) / 3.8)
            if a > 0:
                _blend(px, (cx + x, cy + y), _with_alpha(QColor("#FA282D"), a))
    radius = 1 if low else 2 + int(flash or power > 0.48 or pulse > 0.7)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        for distance in range(1, radius + int(dx == 0) + 1):
            color = "#FFFAC2" if distance == 1 else "#FFD24D" if distance == 2 else "#FF7943"
            px[cx + dx * distance, cy + dy * distance] = QColor(color).darker(155 if low else 100)
    px[cx, cy] = QColor("#FFCE75" if low else "#FFFFFF")
    px[11, 9 - lift] = accent
    return px


# ------------------------------------------------------------------ классическая точка


def _dot(state: str, level: float, t: float, since: float, accent: QColor) -> Pixels:
    light = accent.lighter(165)
    edge = accent.darker(155)
    pulse = max(level, abs(math.sin(t * 3))) if state == "listening" else 0.5
    halo = _with_alpha(accent, 0.10 + pulse * 0.19)
    px = {}
    for y in range(2, 14):
        for x in range(2, 14):
            d = (x - 7.5) ** 2 + (y - 7.5) ** 2
            if d <= 5.7 ** 2:
                px[x, y] = halo if d > 4.6 ** 2 else edge if d > 3.8 ** 2 and y > 7 else accent
    _put(px, [(5, 6), (6, 5), (7, 5)], light)
    return px


# ------------------------------------------------------------------ общий вход

# Регулус — отдельные слои волос, лица, серьги и мундира.
_REG_COLORS = {ch: QColor(rgb) for ch, rgb in {
    "K": "#211a32", "W": "#fffefa", "H": "#d3e2ff", "S": "#a3afd4",
    "V": "#7774ad", "F": "#ffe5d4", "T": "#e6a693", "R": "#993f56",
    "G": "#f8c35b", "L": "#fff09a", "N": "#202452", "B": "#464c89",
    "D": "#3465d7", "I": "#80ecff", "P": "#ff8992",
}.items()}

_REG_HEAD = _grid([
    ".....KS.KKK..K..",
    "...KKWHKWWWKKHK.",
    "..KWWWWWWWWWHHK.",
    ".KHHWWWHWWHWWHHK",
    "..KWSWWHHFSWWHK.",
    ".KWHHWHSTFFHWSVK",
    ".KSHFWHFFFFFHSK.",
    "..KSFTSFFFFFTSK.",
    "..KTTFFFFFFFTK..",
    "...KFTFFFFFTK...",
    "....KKTTTTKK....",
], _REG_COLORS)

_REG_COAT = _grid([
    ".....KGGGGK.....",
    "...KWSKNGNKSWK..",
    "..KWKLWBGNHLKHK.",
    "..KHKNGNLNGNKSK.",
    "..KSKHBGGLBHKVK.",
], _REG_COLORS)


def _regulus(state: str, level: float, t: float, since: float, accent: QColor) -> Pixels:
    c = _REG_COLORS
    px = {(x, y + 11): color for (x, y), color in _REG_COAT.items()}
    head = _REG_HEAD.copy()
    thinking = state == "processing"
    angry = state == "error"
    smug = state == "result"
    # Два коротких моргания за цикл, второе — с задержкой.
    blink = t % 5.3 < 0.13 or 3.5 < t % 5.3 < 3.61
    glance = int(thinking and math.sin(t * 5) > 0)
    for x in (4, 9):
        _put(head, [(x, 6), (x + 1, 6), (x + 2, 6)], c["K"])
        if blink or (smug and since < 0.45):
            _put(head, [(x, 6), (x + 1, 6), (x + 2, 6)], c["F"])
            _put(head, [(x, 7), (x + 1, 7), (x + 2, 7)], c["K"])
        else:
            _put(head, [(x, 7), (x + 1, 7), (x + 2, 7)], c["W"])
            head[x + glance, 7] = c["K"]
            head[x + 1 + glance, 7] = c["L"] if smug else c["G"]
    # Чёлка нависает над левым глазом, кончик чуть отстаёт при движении.
    head[6, 6] = c["H"]
    head[6, 7] = c["S"]
    head[6 + int(math.sin(4 * t) > 0.45), 8] = c["S"]
    if angry:
        _put(head, [(4, 5), (11, 5), (5, 6), (10, 6)], c["R"])
        _put(head, [(7, 9), (8, 9)], c["K"])
        head[9, 9] = c["R"]
        head[12, 3] = head[13, 4] = head[11, 4] = head[12, 5] = accent
    elif smug:
        _put(head, [(7, 9), (8, 9), (9, 9), (10, 8)], c["R"])
        head[10, 5] = head[11, 5] = c["V"]
    elif thinking:
        head[8, 9] = c["R"]
        head[10, 5] = head[11, 5] = c["V"]
    else:
        # Реальный уровень с микрофона часто ниже 0.1 даже во время речи.
        opening = mouth_level(level)
        _put(head, [(7, 9), (8, 9)], c["R"] if not opening else c["K"])
        if opening:
            head[8, 9] = c["P"]
        if opening == 2:
            _put(head, [(7, 10), (8, 10)], c["R"])
            head[8, 9] = c["W"]

    # Подвеска и блик в волосах.
    swing = round(0.7 * math.sin(t * 4.3))
    head[3, 9] = c["G"]
    head[3 + swing, 10] = c["I"]
    head[3 + swing, 11] = c["D"]
    glint = int(t * 6) % 12
    if glint < 6:
        head[5 + glint, 2] = c["H"]
        head[4 + glint, 3] = c["W"]
    if smug:
        head[3 + swing, 10] = c["W"] if int(t * 6) % 2 else c["I"]
        px[5 + glint % 6, 11] = c["L"]
    px.update(head)
    px[8, 13] = accent
    if thinking or angry:
        # Руки сходятся к центру, манжеты перекрывают лацканы.
        reach = min(3, int(since * 20))
        for i in range(reach + 1):
            px[4 + i, 14] = px[11 - i, 13] = c["W"]
            px[4 + i, 15] = px[11 - i, 14] = c["S"]
        px[5 + reach, 14] = px[10 - reach, 13] = c["G"]
        px[6 + reach, 14] = px[9 - reach, 13] = c["F"]
    return px


MASCOTS: dict[str, Callable[[str, float, float, float, QColor], Pixels]] = {
    "robot": _robot,
    "mage": _mage,
    "vampire": _vampire,
    "hunter": _hunter,
    "regulus": _regulus,
    "headless": _headless,
    "dot": _dot,
}

MASCOT_NAMES = {"robot": "Робот", "mage": "Чародей", "vampire": "Вампирша", "hunter": "Охотник",
                "regulus": "Регулус", "headless": "Безголовый", "dot": "Точка"}


def render(name: str, state: str, level: float, t: float, accent: QColor, since: float = 1.0) -> QImage:
    if name not in MASCOTS:   # неизвестный (или старые «gamer»/«slime» из конфига) → робот
        name = "robot"
    # На живом микрофоне даже уверенная речь часто даёт 0.04–0.10.
    # Усиливаем только реакцию пиксельных героев, звук не меняем.
    if state == "listening":
        level = min(1.0, max(0.0, level * 6))
    local = MASCOTS[name](state, level, t, since, accent)
    dx, dy = (0, 0) if name == "dot" else motion(name, state, level, t, since)
    scale = 2 if name == "headless" else 1
    px = {(x + scale * (OFF + dx), y + scale * (OFF + dy)): c for (x, y), c in local.items()}
    # Эффекты по периметру остаются на общей сетке 20×20.
    body = px if scale == 2 else None
    if body is not None:
        px = {}

    if name != "dot":
        fx_floor(px, dy, accent)
        if state == "listening":
            fx_waves(px, level, t, accent)
        elif state == "processing":
            fx_orbit(px, t, accent)
        elif state == "result":
            fx_confetti(px, since, accent)
            fx_sparkles(px, t, since, accent)
        elif state == "error" and since >= SHAKE_S:
            fx_sweat(px, t, dx, dy)

    if body is not None:
        for (x, y), c in px.items():
            for i in range(scale):
                for j in range(scale):
                    _blend(body, (x * scale + i, y * scale + j), c)
        px = body
    side = SIZE * scale
    img = QImage(side, side, QImage.Format.Format_ARGB32)
    img.fill(0)
    for (x, y), color in px.items():
        if 0 <= x < side and 0 <= y < side:
            img.setPixelColor(x, y, color)
    return img
