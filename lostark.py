"""공식 Lostark Open API. 캐릭터명 기반의 조회이며 STOVE 소유권을 인증하지 않는다."""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from collections import OrderedDict, deque
from dataclasses import replace
from decimal import Decimal
from urllib.parse import quote, urlsplit

import aiohttp
from model import UserError, character, character_name, gears, make_page, merge

ORIGIN = "https://developer-lostark.game.onstove.com"
KEY_SITE = ORIGIN + "/getting-started/"
KEY_HELP = "운영자가 로스트아크 API 키를 설정한 후 사용할 수 있어요."
UNAVAILABLE = "로스트아크 API에 연결할 수 없어요. 잠시 후 다시 시도해 주세요."
INVALID = "로스트아크 응답을 확인하지 못했어요. 잠시 후 다시 시도해 주세요."
MISSING = "캐릭터가 조회되지 않아요. 게임 닉네임과 점검 여부를 확인해 주세요."


def clean_key(raw: str) -> str:
    raw = re.sub(r"(?i)^bearer\s+", "", raw.strip()).strip()
    if not raw:
        raise UserError("로스트아크 API 키를 입력해 주세요.")
    if len(raw) > 8000 or not re.fullmatch(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", raw):
        raise UserError("로스트아크 개발자 포털의 MY CLIENTS에서 JWT 키 전체를 복사해 주세요.")
    return raw


class LostArk:
    """공식 API의 중복 요청을 합치고 현재 페이지의 프로필만 확인한다."""

    def __init__(self, key=""):
        self._key = clean_key(key)
        self._session = None
        self._recent = deque()
        self._resume = 0.0
        self._slots = asyncio.Semaphore(5)
        self._clock = time.monotonic
        self._cache = OrderedDict()
        self._locks = [asyncio.Lock() for _ in range(64)]
        self._media = asyncio.Semaphore(8)

    async def close(self):
        self._cache.clear()
        if self._session is not None:
            await self._session.close()
            self._session = None

    def session(self):
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=8, connect=4),
                cookie_jar=aiohttp.DummyCookieJar(),
                trust_env=False,
            )
        return self._session

    def _budget(self):
        now = self._clock()
        while self._recent and now - self._recent[0] >= 60:
            self._recent.popleft()
        if len(self._recent) >= 95:
            self._resume = max(self._resume, self._recent[0] + 60)
        if now < self._resume:
            wait = max(1, math.ceil(self._resume - now))
            raise UserError(f"로아 조회 한도에 도달했어요. 약 {wait}초 후 다시 검색해 주세요.")
        self._recent.append(now)

    async def _request(self, path):
        if not self._key:
            raise UserError(KEY_HELP)
        async with self._slots:
            self._budget()
            try:
                async with self.session().get(
                    ORIGIN + path,
                    allow_redirects=False,
                    headers={"Authorization": "bearer " + self._key, "Accept": "application/json"},
                ) as response:
                    status = response.status
                    if status == 429 or response.headers.get("X-RateLimit-Remaining") == "0":
                        reset = response.headers.get("X-RateLimit-Reset", "")
                        wait = int(reset) - time.time() + 1 if re.fullmatch(r"[0-9]{10}", reset) else 60
                        self._resume = max(self._resume, self._clock() + min(61, max(1, wait)))
                    if status == 429:
                        raise UserError("로아 API 조회 한도를 다 썼어요. 1분 뒤 다시 시도해 주세요.")
                    if status in (401, 403):
                        raise UserError(
                            "로아 API 인증에 실패했어요. 운영자가 API 키와 권한을 확인해 주세요."
                        )
                    if status in (204, 400, 404):
                        raise UserError(MISSING)
                    if status != 200:
                        raise UserError(UNAVAILABLE)
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(16384):
                        body.extend(chunk)
                        if len(body) > 2_000_000:
                            raise UserError(INVALID)
                    return json.loads(body, parse_float=Decimal)
            except (aiohttp.ClientError, TimeoutError, OSError):
                raise UserError(UNAVAILABLE) from None
            except (ValueError, RecursionError):
                raise UserError(INVALID) from None

    async def get(self, kind, name):
        name = character_name(name)
        key = (kind, name.casefold())
        async with self._locks[hash(key) % len(self._locks)]:
            cached = self._cache.get(key)
            if cached and cached[0] > self._clock():
                return cached[1]
            encoded = quote(name, safe="")
            uri = (
                f"/characters/{encoded}/siblings"
                if kind == "siblings"
                else f"/armories/characters/{encoded}/{kind}"
            )
            data = await self._request(uri)
            if kind == "profiles":
                if not data:
                    raise UserError(MISSING)
                result = character(data)
                if result.name.casefold() != name.casefold():
                    raise UserError(INVALID)
            elif not isinstance(data, list):
                raise UserError(INVALID)
            elif kind == "equipment":
                result = gears(data)
            else:
                members = []
                for row in data:
                    try:
                        members.append(character(row))
                    except UserError:
                        continue
                result = tuple(members)
            self._cache[key] = (self._clock() + 90, result)
            self._cache.move_to_end(key)
            while len(self._cache) > 420:
                self._cache.popitem(last=False)
            return result

    async def optional(self, kind, name):
        try:
            return await self.get(kind, name)
        except UserError:
            return None

    async def search(self, name, index=None, all_servers=False):
        main = await self.get("profiles", name)
        siblings, items = await asyncio.gather(
            self.optional("siblings", main.name), self.optional("equipment", main.name)
        )
        page = make_page(main, siblings, index, all_servers)

        async def enrich(member):
            if member == page.main or (member.power is not None and member.image):
                return member
            extra = await self.optional("profiles", member.name)
            if not extra:
                return member
            return replace(
                merge(member, extra), item=member.item if member.item is not None else extra.item
            )

        members = await asyncio.gather(*(enrich(m) for m in page.roster))
        return replace(page, roster=tuple(members), gear=items or ((), ()), missing_gear=items is None)

    async def _image(self, url):
        if not permitted(url):
            return None
        try:
            # 이미지 요청에는 로스트아크 인증 헤더를 보내지 않는다.
            async with (
                self._media,
                self.session().get(url, allow_redirects=False, timeout=aiohttp.ClientTimeout(total=4)) as r,
            ):
                if r.status != 200 or (r.content_length or 0) > 4000000:
                    return None
                data = bytearray()
                async for piece in r.content.iter_chunked(16384):
                    data.extend(piece)
                    if len(data) > 4000000:
                        return None
                if data.startswith(b"\x89PNG\r\n\x1a\n"):
                    mime = "png"
                elif data.startswith(b"\xff\xd8\xff"):
                    mime = "jpeg"
                elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                    mime = "webp"
                else:
                    return None
                return mime, bytes(data)
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError):
            return None

    async def pictures(self, page):
        urls = (
            [page.main.image]
            + [g.icon for side in page.gear for g in side]
            + [p.image for p in page.roster]
        )
        found = {}

        async def read(url):
            pair = await self._image(url)
            if pair:
                found[url] = pair

        try:
            async with asyncio.timeout(8):
                await asyncio.gather(*(read(u) for u in dict.fromkeys(urls) if u))
        except TimeoutError:
            pass
        return found


def permitted(url):
    try:
        parsed = urlsplit(url)
        return parsed.scheme == "https" and parsed.netloc.lower() in {
            "cdn-lostark.game.onstove.com",
            "lostark.game.onstove.com",
        }
    except (ValueError, TypeError):
        return False
