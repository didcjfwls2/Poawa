"""클라우드용 로아 검색 봇. 접속 정보는 실행할 때만 읽는다."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import signal
import sys
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import discord
from bot import SearchClient
from lostark import clean_key
from model import UserError

for category in ("discord", "aiohttp"):
    log = logging.getLogger(category)
    log.addHandler(logging.NullHandler())
    log.propagate = False


def guild_number(value):
    value = value.strip()
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{15,20}", value) or not 0 < int(value) < 2**64:
        raise UserError("서버 아이콘을 우클릭한 뒤 ‘서버 ID 복사’로 가져온 숫자를 넣어 주세요.")
    return int(value)


def token_value(value):
    value = re.sub(r"(?i)^bot\s+", "", value.strip()).strip()
    if (
        not value
        or not value.isascii()
        or any(c.isspace() for c in value)
        or value.startswith("eyJ")
        or len(value) < 20
        or len(value) > 512
        or "://" in value
    ):
        raise UserError("개발자 포털의 Bot 탭에서 복사한 봇 토큰을 넣어 주세요.")
    return value


@dataclass(frozen=True)
class Config:
    token: str = field(repr=False)
    key: str = field(repr=False)
    guild: int | None = None


def config(env):
    raw_token = env.get("DISCORD_TOKEN", "").strip()
    raw_key = env.get("LOSTARK_API_KEY", "").strip()
    missing = [
        key for key, value in (("DISCORD_TOKEN", raw_token), ("LOSTARK_API_KEY", raw_key)) if not value
    ]
    if missing:
        raise UserError("Railway Variables에 " + ", ".join(missing) + " 값을 추가하고 다시 배포하세요.")
    try:
        token = token_value(raw_token)
    except UserError:
        raise UserError("DISCORD_TOKEN에 검색 봇의 Bot 토큰 전체를 넣으세요.") from None
    try:
        key = clean_key(raw_key)
    except UserError:
        raise UserError("LOSTARK_API_KEY에 MY CLIENTS의 로스트아크 JWT 키 전체를 넣으세요.") from None
    try:
        guild = guild_number(env.get("DISCORD_GUILD_ID", ""))
    except UserError:
        raise UserError(
            "DISCORD_GUILD_ID에는 서버 ID 숫자만 입력하세요. 전체 서버에 등록하려면 변수를 빼세요."
        ) from None
    return Config(token, key, guild)


class Status:
    """허용한 상태 문구와 디스코드 초대 주소만 서비스 로그에 출력한다."""

    def __init__(self, guild):
        self.where = "지정 서버" if guild else "전체 서버"
        self.invite = ""
        self.last = None

    def __call__(self, kind, text):
        if kind == "invite":
            url = urlsplit(text)
            if url.scheme == "https" and url.netloc == "discord.com" and url.path == "/oauth2/authorize":
                self.invite = text
            return
        if kind == "online":
            line = "연결 완료 · /캐릭터검색 · " + self.where
        elif kind == "wait":
            line = "검색 봇이 초대를 기다리고 있어요. 서버 ID와 초대 권한을 확인하세요."
            if self.invite:
                line += " 초대 주소 " + self.invite
        elif kind in {"busy", "warning"}:
            line = text
        else:
            return
        if line != self.last:
            print(line, flush=True)
            self.last = line


async def serve(settings, stop):
    if stop.is_set():
        return 0
    async with SearchClient(settings.guild, Status(settings.guild), settings.key) as client:
        running = asyncio.create_task(client.start(settings.token, reconnect=True))
        stopping = asyncio.create_task(stop.wait())
        try:
            await asyncio.wait((running, stopping), return_when=asyncio.FIRST_COMPLETED)
            if stop.is_set():
                print("종료 요청을 받아 검색 봇을 중지합니다.", flush=True)
                return 0
            await running
            print("연결이 종료됐어요. 서비스 재시작을 요청합니다.", flush=True)
            return 1
        finally:
            for task in (running, stopping):
                if not task.done():
                    task.cancel()
            await asyncio.gather(running, stopping, return_exceptions=True)


async def run(settings):
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    signals = (signal.SIGTERM, signal.SIGINT)
    for sig in signals:
        loop.add_signal_handler(sig, stop.set)
    try:
        print("캐릭터 검색 봇 1.3 · 디스코드에 연결 중…", flush=True)
        return await serve(settings, stop)
    finally:
        for sig in signals:
            loop.remove_signal_handler(sig)


def check():
    """이미지 빌드 시 네트워크 호출이나 실제 키 없이 검사한다."""
    folder = Path(__file__).resolve().parent / "checks"
    suite = unittest.defaultTestLoader.discover(str(folder), pattern="test_*.py")
    if not suite.countTestCases():
        raise RuntimeError("테스트 파일이 없습니다.")
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():
        return 1
    print("점검 완료 · /캐릭터검색 1개 · 캐릭터명 직접 입력 · 한국어 PNG 카드")
    return 0


def main():
    if sys.argv[1:] == ["--check"]:
        return check()
    if sys.argv[1:]:
        raise UserError("접속 정보는 실행 명령에 넣지 말고 Railway Variables에 등록하세요.")
    env = {
        name: os.environ.pop(name, "") for name in ("DISCORD_TOKEN", "LOSTARK_API_KEY", "DISCORD_GUILD_ID")
    }
    return asyncio.run(run(config(env)))


def entry():
    try:
        return main()
    except UserError as error:
        print("설정 확인 ·", error, flush=True)
        return 2
    except discord.LoginFailure:
        print("로그인 실패 · 검색용 앱의 DISCORD_TOKEN을 확인해 주세요.", flush=True)
        return 2
    except discord.PrivilegedIntentsRequired:
        print("디스코드 권한 오류 · 원본 봇은 특수 권한을 요청하지 않아요.", flush=True)
        return 2
    except (
        discord.HTTPException,
        discord.GatewayNotFound,
        discord.ConnectionClosed,
        OSError,
        TimeoutError,
    ):
        print("연결 실패 · 디스코드 상태와 서비스의 외부 연결을 확인해 주세요.", flush=True)
        return 1
    except KeyboardInterrupt:
        return 0
    except Exception as error:  # noqa: BLE001 - 외부 예외 본문에 포함될 수 있는 토큰과 URL을 기록하지 않는다.
        print("검색 봇 시작 실패 ·", type(error).__name__, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(entry())
