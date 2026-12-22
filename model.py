"""캐릭터와 원정대 정보 정리. 개인별 검색 내용은 파일에 기록하지 않는다."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields, replace
from decimal import Decimal
from unicodedata import normalize

PER_PAGE = 9


class UserError(Exception):
    """사용자에게 그대로 안내해도 되는 문구."""


def clean(value):
    if value is None:
        return ""
    return re.sub(r"<[^>]+>|[\x00-\x1f]", "", str(value)).strip()[:256]


def character_name(value):
    name = normalize("NFC", value.strip()) if isinstance(value, str) else ""
    if not re.fullmatch(r"[가-힣A-Za-z0-9]{1,24}", name):
        raise UserError("공백이나 특수문자 없이 정확한 캐릭터명을 직접 입력해 주세요.")
    return name


def numeric(value):
    s = clean(value)
    if not re.fullmatch(r"(?:\d{1,12}|\d{1,3}(?:,\d{3}){1,3})(?:\.\d{1,8})?", s):
        return None
    return Decimal(s.replace(",", ""))


def fmt(value):
    return f"{value:,.2f}" if value is not None else "—"


def level(value):
    return "Lv. " + (str(int(value)) if value is not None else "—")


@dataclass(frozen=True)
class Character:
    name: str
    server: str = ""
    job: str = ""
    level: Decimal | None = None
    item: Decimal | None = None
    power: Decimal | None = None
    image: str = ""
    title: str = ""
    guild: str = ""
    expedition: Decimal | None = None
    honor: Decimal | None = None
    town: str = ""
    town_level: Decimal | None = None


def character(data):
    if not isinstance(data, dict):
        raise UserError("캐릭터 정보를 읽을 수 없어요.")
    if isinstance(data.get("ArmoryProfile"), dict):
        data = data["ArmoryProfile"]
    get = data.get
    return Character(
        character_name(get("CharacterName")),
        clean(get("ServerName")),
        clean(get("CharacterClassName")),
        numeric(get("CharacterLevel")),
        numeric(get("ItemAvgLevel")),
        numeric(get("CombatPower")),
        clean(get("CharacterImage")),
        clean(get("Title")),
        clean(get("GuildName")),
        numeric(get("ExpeditionLevel")),
        numeric(get("HonorPoint")),
        clean(get("TownName")),
        numeric(get("TownLevel")),
    )


def merge(base, detail):
    if not base:
        return detail
    return replace(
        base,
        **{
            f.name: getattr(detail, f.name)
            for f in fields(detail)
            if getattr(detail, f.name) not in (None, "")
        },
    )


@dataclass(frozen=True)
class Gear:
    kind: str
    grade: str
    icon: str


LEFT = ("투구", "어깨", "상의", "하의", "장갑", "무기", "완갑")
RIGHT = ("목걸이", "귀걸이", "반지", "팔찌", "어빌리티스톤", "나침반", "부적", "문장")


def gears(rows):
    items = [
        Gear(clean(x["Type"]).replace(" ", ""), clean(x.get("Grade")), clean(x.get("Icon")))
        for x in rows
        if isinstance(x, dict) and x.get("Type")
    ]

    def group(order):
        return [x for name in order for x in items if x.kind == name]

    left = group(LEFT) + [x for x in items if x.kind not in LEFT + RIGHT]
    return tuple(left[:8]), tuple(group(RIGHT)[:8])


@dataclass(frozen=True)
class Page:
    main: Character
    roster: tuple[Character, ...]
    total: int
    index: int
    pages: int
    all_servers: bool
    multiple: bool
    missing_roster: bool
    gear: tuple = ((), ())
    missing_gear: bool = False


def make_page(main, roster, index=None, all_servers=False):
    people = {p.name.casefold(): p for p in roster or ()}
    key = main.name.casefold()
    main = merge(people.get(key), main)
    people[key] = main
    multiple = bool(main.server and any(c.server and c.server != main.server for c in people.values()))
    all_servers = bool(all_servers and multiple)
    visible = [
        p
        for p in people.values()
        if all_servers or not main.server or not p.server or p.server == main.server
    ]
    visible.sort(key=lambda p: (-(p.item if p.item is not None else -1), p.name))
    pages = (len(visible) + PER_PAGE - 1) // PER_PAGE
    if index is None:
        index = visible.index(main) // PER_PAGE
    index = max(0, min(index, pages - 1))
    return Page(
        main,
        tuple(visible[index * PER_PAGE : (index + 1) * PER_PAGE]),
        len(visible),
        index,
        pages,
        all_servers,
        multiple,
        not roster,
    )
