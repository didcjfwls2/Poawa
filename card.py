"""한국어 통계 카드. SVG에 API 수치와 공식 이미지 데이터를 넣고 PNG로 렌더링한다."""

from __future__ import annotations

import re
import struct
from base64 import b64encode
from html import escape
from pathlib import Path

import resvg_py
from model import fmt, level

FONTS = Path(__file__).resolve().parents[1] / "fonts"
WHITE = "#f5f7fc"
SUB = "#b1bdcf"
LINE = "#324050"
MINT = "#78ebcf"
ITEM = "#d9b5ff"
POWER = "#ffd08b"
SYMBOLS = {
    "item": "M12 2 21.5 12 12 22 2.5 12Z M12 7.25 16.5 12 12 16.75 7.5 12Z",
    "power": "M3 21 8 16 M3.7 13.7 10.3 20.3 M7 17 4.2 14.2 M6 15.5 17.5 4 21.5 2.5 20 6.5 8.5 18 M16 16 21 21 M14 20 20 14 M13.6 15.7 16 18 18 16 15.7 13.6 M10.3 7.8 6.5 4 2.5 2.5 4 6.5 7.8 10.3",
    "flag": "M5 22V3 M5 4 Q9 1 13 3 T21 4 V14 Q17 16 13 14 T5 15",
    "guild": "M12 2 21 5V11C21 16 17 20 12 22 7 20 3 16 3 11V5Z M8 9 12 13 16 9 M12 13V17",
    "town": "M3 21V5 H6V8H9V3H15V8H18V5H21V21Z M9 21V17 A3 3 0 0 1 15 17V21 M12 7V10",
    "honor": "M7.5 13 5 22 12 19 19 22 16.5 13 M12 2 A6.7 6.7 0 1 0 12 15.4 A6.7 6.7 0 1 0 12 2 M12 6 14.6 8.7 12 11.4 9.4 8.7Z",
    "people": "M9.3 3 A4 4 0 1 0 9.3 11 A4 4 0 1 0 9.3 3 M2 21V19 Q2 14.7 7 14.7H11.5 Q16.3 14.7 16.3 19V21 M16 3.7 Q19.6 4.4 19.6 7.5 Q19.6 10.2 16.5 11.1 M18.5 14.8 Q22 16.1 22 19V21",
    "sort": "M4 5H14 M4 11H11 M4 17H8 M18 4V20 M14 16 18 20 22 16",
    "server": "M12 2 A10 10 0 1 0 12 22 A10 10 0 1 0 12 2 M2 12H22 M12 2C5 8 5 16 12 22 M12 2C19 8 19 16 12 22",
    "crown": "M4 16 2 6 8 10 12 3 16 10 22 6 20 16Z M5 20H19",
    "star": "M12 1 14.8 9.2 23 12 14.8 14.8 12 23 9.2 14.8 1 12 9.2 9.2Z",
}
EDGES = {
    "에스더": "#83e7dd",
    "고대": "#ceb887",
    "유물": "#ef926e",
    "전설": "#ffd173",
    "영웅": "#ab89e6",
    "희귀": "#7ba8fa",
    "고급": "#8ece92",
}
DEFS = """
<linearGradient id="top" x2="1" y2=".65"><stop stop-color="#112124"/><stop offset=".5" stop-color="#161e2b"/><stop offset="1" stop-color="#131924"/></linearGradient>
<linearGradient id="current"><stop stop-color="#1e403f"/><stop offset="1" stop-color="#192e34"/></linearGradient>
<linearGradient id="regular"><stop stop-color="#1e2735"/><stop offset="1" stop-color="#1a222f"/></linearGradient>
<linearGradient id="fade"><stop stop-color="white" stop-opacity="0"/><stop offset=".16" stop-color="white"/><stop offset=".84" stop-color="white"/><stop offset="1" stop-color="white" stop-opacity="0"/></linearGradient>
<linearGradient id="fadeY" x2="0" y2="1"><stop stop-color="white" stop-opacity="0"/><stop offset=".055" stop-color="white"/><stop offset=".94" stop-color="white"/><stop offset="1" stop-color="white" stop-opacity="0"/></linearGradient>
"""


def units(s):
    return sum(0.89 if ord(c) > 255 else 0.30 if c in " ,.:il" else 0.64 for c in s)


# 유지할 디자인의 좌표와 전송할 이미지 해상도를 분리한다.
SCALE = 15 / 11
DESIGN_WIDTH = 1080
PROFILE_HEIGHT = 552
OUTPUT_WIDTH = round(DESIGN_WIDTH * SCALE)


def svg_card(page, pictures, part="full"):
    height = 655 + 149 * ((len(page.roster) + 2) // 3)
    top, bottom = {"full": (0, height), "profile": (0, PROFILE_HEIGHT), "roster": (PROFILE_HEIGHT, height)}[
        part
    ]
    pixel_height = round(bottom * SCALE) - round(top * SCALE)
    main = page.main
    out = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{OUTPUT_WIDTH}" height="{pixel_height}" viewBox="0 {top} {DESIGN_WIDTH} {bottom - top}" '
            f'preserveAspectRatio="none" font-family="Pretendard"><defs>{DEFS}</defs>'
        )
    ]
    put = out.append

    def box(x, y, w, h, fill, r=0, stroke="none", sw=1):
        put(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
        )

    def line(x, y, x2, y2, color=LINE):
        put(f'<path d="M{x} {y}L{x2} {y2}" stroke="{color}" stroke-width="1.5"/>')

    def icon(key, x, y, size, color):
        fill = color if key == "star" else "none"
        put(
            f'<path transform="translate({x - size / 2} {y - size / 2}) scale({size / 24})" d="{SYMBOLS[key]}" fill="{fill}" stroke="{color}" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"/>'
        )

    def txt(s, x, y, size=24, weight=500, fill=WHITE, width=540, anchor="start"):
        s = re.sub(r"[\x00-\x1f\ud800-\udfff]", "", str(s or "—"))
        if len(s) > int(width / 10) + 1:
            s = s[: int(width / 10)] + "…"
        size = min(size, width / max(0.1, units(s)))
        put(
            f'<text x="{x}" y="{y + size * 0.35}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" fill="{fill}">{escape(s)}</text>'
        )

    def image(url, x, y, w, h, mode="xMidYMid meet"):
        mime, data = pictures[url]
        if mime not in ("png", "jpeg", "webp"):
            return
        put(
            f'<image x="{x}" y="{y}" width="{w}" height="{h}" preserveAspectRatio="{mode}" xlink:href="data:image/{mime};base64,{b64encode(data).decode("ascii")}"/>'
        )

    box(0, 0, 1080, height, "#10151e")
    if part != "roster":
        box(0, 0, 1080, 552, "url(#top)")
        for radius in (191, 207, 249):
            put(f'<circle cx="254" cy="275" r="{radius}" fill="none" stroke="#2a4449" />')
        put(
            '<circle cx="254" cy="275" r="204" stroke="#31554e" fill="none" stroke-width="5" stroke-dasharray="1 16.8"/>'
        )
        for x, y, size in [
            (131, 76, 9),
            (402, 109, 8),
            (61, 39, 5),
            (365, 470, 9),
            (118, 408, 8),
            (156, 496, 5),
            (407, 337, 9),
            (391, 56, 5),
        ]:
            icon("star", x, y, size, "#59857e")
        put('<g transform="translate(1013 60) rotate(45)">')
        for k in (45, 62, 79):
            box(-k, -k, k * 2, k * 2, "none", 0, "#263740")
        put("</g>")
        icon("star", 1013, 60, 27, "#355450")
        if main.image in pictures:
            # 세로로 긴 PNG의 경우 캐릭터 그림 경계에서 배경을 부드럽게 연결한다.
            mime, raw = pictures[main.image]
            w, h = 490, 536
            if mime == "png" and len(raw) >= 24 and raw[12:16] == b"IHDR":
                iw, ih = struct.unpack(">II", raw[16:24])
                if iw and ih:
                    ratio = min(490 / iw, 536 / ih)
                    w, h = iw * ratio, ih * ratio
            x, y = 254 - w / 2, 275 - h / 2
            for mask, gradient in (("horiz", "fade"), ("vert", "fadeY")):
                put(
                    f'<mask id="{mask}"><rect x="{x}" y="{y}" width="{w}" height="{h}" fill="url(#{gradient})"/></mask>'
                )
            put('<g mask="url(#horiz)"><g mask="url(#vert)">')
            image(main.image, x, y, w, h)
            put("</g></g>")
        else:
            icon("guild", 254, 225, 90, "#72ccbb")
            txt(main.job or "모험가", 254, 308, 33, 700, WHITE, 300, "middle")
            txt("캐릭터 이미지 없음", 254, 352, 21, 500, SUB, 300, "middle")
        for side, items in enumerate(page.gear):
            x = 425 if side else 34
            for j, g in enumerate(items):
                y = (552 - len(items) * 60 + 11) // 2 + j * 60
                box(x - 2, y - 2, 53, 53, "#10141d", 10)
                box(x, y, 49, 49, "#242a38", 8, EDGES.get(g.grade, "#677892"), 1.6)
                if g.icon in pictures:
                    k = f"s{side}_{j}"
                    put(
                        f'<clipPath id="{k}"><rect x="{x + 2}" y="{y + 2}" width="45" height="45" rx="6"/></clipPath><g clip-path="url(#{k})">'
                    )
                    image(g.icon, x + 2, y + 2, 45, 45)
                    put("</g>")
                else:
                    txt(g.kind[:2], x + 24, y + 24, 17, 600, SUB, 42, "middle")
        icon("crown" if main.title else "flag", 549, 54, 27, MINT)
        txt(main.title or "모험가", 574, 54, 25, 600, MINT, 390)
        txt(main.name, 533, 111, 58, 800, WHITE, 501)
        job = main.job or "모험가"
        txt(job, 535, 172, 29, 700, WHITE, 177)
        start = 535 + min(177, units(job) * 29) + 17
        line(start, 162, start, 182, "#526073")
        txt(level(main.level), start + 17, 172, 26, 600, SUB, 97)
        if main.server:
            line(start + 114, 162, start + 114, 182, "#526073")
            txt(main.server, start + 131, 172, 24, 500, SUB, 900 - start)
        for y in (212, 351):
            line(535, y, 1036, y)
        line(777, 242, 777, 316)
        for x, key, label, value, color in [
            (535, "item", "아이템 레벨", main.item, ITEM),
            (800, "power", "전투력", main.power, POWER),
        ]:
            icon(key, x + 12, 251, 24, color)
            txt(label, x + 34, 251, 23, 600, SUB)
            txt(fmt(value), x - 1, 302, 51, 700, color, 230)
        rows = [
            ("flag", "원정대", level(main.expedition)),
            ("honor", "명예", f"{main.honor:,.0f}" if main.honor is not None else "—"),
            ("guild", "길드", main.guild),
            ("town", "영지", main.town or level(main.town_level)),
        ]
        for j, (key, label, value) in enumerate(rows):
            y = 389 + 41 * j
            icon(key, 548, y, 24, "#93a3b6")
            txt(label, 574, y, 23, 500, SUB)
            town = key == "town" and main.town and main.town_level is not None
            txt(value, 693, y, 26, 600, WHITE, 235 if town else 340)
            if town:
                txt(level(main.town_level), 693 + min(units(value) * 26, 235) + 12, y, 22, 600, MINT, 88)
        line(0, 551, 1080, 551)
    if part != "profile":
        icon("people", 47, 597, 32, MINT)
        txt("전체 서버" if page.all_servers else "원정대", 77, 597, 32, 700)
        txt(
            "목록 조회 지연" if page.missing_roster else f"{page.total}명",
            215 if page.all_servers else 176,
            598,
            25,
            600,
            MINT,
        )
        if not page.missing_roster:
            icon("sort", 901, 597, 22, SUB)
        txt(
            "검색한 캐릭터만 표시" if page.missing_roster else "아이템 레벨순",
            1047,
            597,
            22,
            500,
            SUB,
            260,
            "end",
        )
        if page.pages > 1:
            txt(f"{page.index + 1} / {page.pages}", 859, 597, 23, 700, MINT, 130, "end")
        for i, m in enumerate(page.roster):
            x = 30 + i % 3 * 345
            y = 640 + i // 3 * 149
            focus = m.name == main.name
            box(
                x,
                y,
                330,
                135,
                "url(#current)" if focus else "url(#regular)",
                16,
                "#71dfc4" if focus else "#2d394a",
                2.8 if focus else 1.4,
            )
            cx, cy = x + 49, y + 45
            put(
                f'<circle cx="{cx}" cy="{cy}" r="30" fill="#2f4051" stroke="{MINT if focus else "#455265"}" stroke-width="2"/>'
            )
            if m.image in pictures:
                put(
                    f'<clipPath id="face{i}"><circle cx="{cx}" cy="{cy}" r="29"/></clipPath><g clip-path="url(#face{i})">'
                )
                image(m.image, cx - 92, cy - 35, 184, 184, "xMidYMin slice")
                put("</g>")
            else:
                txt((m.job or m.name)[0], cx, cy, 26, 700, WHITE, 52, "middle")
            role = m.server if page.all_servers and m.server else level(m.level)
            txt(
                (m.job or "모험가") + "  ·  " + role,
                x + 95,
                y + 27,
                21,
                500,
                "#a6dace" if focus else SUB,
                221,
            )
            txt(m.name, x + 94, y + 60, 30, 700, MINT if focus else WHITE, 224)
            line(x + 20, y + 85, x + 310, y + 85, "#315853" if focus else "#303c4c")
            icon("item", x + 29, y + 110, 23, ITEM)
            txt(fmt(m.item), x + 48, y + 110, 25, 600, ITEM, 110)
            icon("power", x + 183, y + 110, 22, POWER)
            txt(fmt(m.power), x + 203, y + 110, 25, 600, POWER, 113)
    put("</svg>")
    return "".join(out)


def render(page, pictures, part="full"):
    return resvg_py.svg_to_bytes(
        svg_string=svg_card(page, pictures, part),
        font_dirs=[str(FONTS)],
        skip_system_fonts=True,
        font_family="Pretendard",
    )


def render_reply(page, pictures, combined=False):
    """두 가로형 이미지를 각각 그려 채팅창에서 세로로 긴 이미지의 축소를 줄인다."""
    parts = ("full",) if combined else ("profile", "roster")
    return tuple(render(page, pictures, part) for part in parts)
