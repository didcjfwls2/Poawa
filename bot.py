"""디스코드의 /캐릭터검색 등록과 응답. 검색 결과 메뉴는 재시작 후에도 동작한다."""

from __future__ import annotations

import asyncio
import io
from contextlib import ExitStack, closing
from urllib.parse import quote

import discord
from card import render_reply
from discord import app_commands as ac
from lostark import LostArk
from model import UserError, character_name, fmt, level

COMMAND = "캐릭터검색"
NO_PINGS = discord.AllowedMentions.none()


def controls(page, owner, *, combined=False, media=(), notice=None, legacy=False):
    # 단일 이미지 갤러리 두 개를 같은 메시지에 쌓아 자동 모자이크를 피한다.
    view = discord.ui.View(timeout=None) if legacy else discord.ui.LayoutView(timeout=None)
    if not legacy:
        if notice:
            view.add_item(discord.ui.TextDisplay(notice))
        for filename, alt in media:
            gallery = discord.ui.MediaGallery()
            gallery.add_item(media="attachment://" + filename, description=alt[:256])
            view.add_item(gallery)

    def cid(action, index=page.index, all_servers=page.all_servers, one=combined):
        base = f"loa1:{owner}:{action}:{page.main.name}:{index}:{int(all_servers)}"
        return base + (":one" if one else "")

    def row(index, *items):
        if legacy:
            for item in items:
                item.row = index
                view.add_item(item)
        else:
            view.add_item(discord.ui.ActionRow(*items))

    if len(page.roster) > 1 or page.roster[0].name != page.main.name:
        options = [
            discord.SelectOption(
                label=m.name,
                value=m.name,
                description="  ·  ".join(
                    filter(None, (m.job, level(m.level), "아이템 " + fmt(m.item), m.server))
                )[:100],
            )
            for m in page.roster
        ]
        row(
            0, discord.ui.Select(custom_id=cid("select"), placeholder="원정대 캐릭터 선택", options=options)
        )

    buttons = []

    def button(label, ident, disabled=False):
        buttons.append(
            discord.ui.Button(
                label=label, style=discord.ButtonStyle.secondary, custom_id=ident, disabled=disabled
            )
        )

    if page.pages > 1:
        button("이전", cid("prev", max(0, page.index - 1)), page.index == 0)
        button("다음", cid("next", page.index + 1), page.index == page.pages - 1)
    if page.multiple:
        button("같은 서버" if page.all_servers else "전체 서버", cid("scope", 0, not page.all_servers))
    if media and not legacy:
        button("크게 보기" if combined else "한 장 보기", cid("layout", one=not combined))
    url = "https://lostark.game.onstove.com/Profile/Character/" + quote(page.main.name, safe="")
    buttons.append(discord.ui.Button(label="전투정보실", url=url))
    row(1, *buttons)
    # 상호작용은 재시작 후에도 on_interaction에서 ID를 읽어 처리한다.
    view.stop()
    return view


def describe(page):
    m = page.main
    heading = " · ".join(
        filter(
            None,
            [
                m.name,
                m.server,
                m.job,
                level(m.level),
                "아이템 레벨 " + fmt(m.item),
                "전투력 " + fmt(m.power),
            ],
        )
    )
    info = " · ".join(
        filter(
            None,
            [
                m.title,
                "원정대 " + level(m.expedition),
                "명예 " + (str(m.honor) if m.honor is not None else "—"),
                "길드 " + (m.guild or "—"),
                "영지 " + (m.town or "—") + (" " + level(m.town_level) if m.town_level is not None else ""),
            ],
        )
    )
    title = ("전체 서버 " if page.all_servers else "원정대 ") + str(page.total) + "명"
    if page.pages > 1:
        title += f" ({page.index + 1}/{page.pages})"
    if page.missing_roster:
        title = "원정대 목록을 불러오지 못했어요."
    rows = [
        " · ".join(
            filter(None, [m.name, m.job, m.server if page.all_servers else "", fmt(m.item), fmt(m.power)])
        )
        for m in page.roster
    ]
    return "\n".join([heading, info, "", title, *rows])


async def private(i, text):
    await i.response.send_message(text, ephemeral=True, allowed_mentions=NO_PINGS)


class SearchClient(discord.Client):
    def __init__(self, guild, report, loa_key):
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(intents=intents, allowed_mentions=NO_PINGS)
        self.target = guild
        self.scope = discord.Object(id=guild) if guild else None
        self.loa = LostArk(loa_key)
        self.report = report
        self.synced = False
        self.sync_lock = asyncio.Lock()
        self.retry_task = None
        self.busy = set()
        self.tree = ac.CommandTree(self)
        self.cmd = ac.Command(
            name=COMMAND,
            description="로스트아크 캐릭터와 원정대를 한눈에 확인합니다.",
            callback=self.search_command,
        )
        self.tree.add_command(self.cmd, guild=self.scope)

    def payload(self):
        payload = self.cmd.to_dict(self.tree)
        payload["options"][0]["autocomplete"] = False
        return payload

    async def setup_hook(self):
        if self.application and self.application.interactions_endpoint_url:
            raise UserError("디스코드 개발자 포털에서 검색 봇의 Interactions Endpoint URL을 비워 주세요.")
        extra = {"guild": self.scope, "disable_guild_select": True} if self.target else {}
        url = discord.utils.oauth_url(
            self.user.id,
            scopes=("bot", "applications.commands"),
            permissions=discord.Permissions(view_channel=True, send_messages=True, attach_files=True),
            **extra,
        )
        self.report("invite", url + "&integration_type=0")
        self.retry_task = asyncio.create_task(self.retry())

    async def retry(self):
        await self.wait_until_ready()
        while not self.is_closed():
            await asyncio.sleep(45)
            if self.is_ready() and not self.synced and (not self.target or self.get_guild(self.target)):
                await self.sync_commands()

    async def close(self):
        if self.retry_task is not None:
            self.retry_task.cancel()
            await asyncio.gather(self.retry_task, return_exceptions=True)
        await self.loa.close()
        await super().close()

    async def on_ready(self):
        await self.sync_commands()

    async def on_resumed(self):
        await self.sync_commands()

    async def on_guild_join(self, guild):
        if not self.target or guild.id == self.target:
            await self.sync_commands()

    async def on_guild_available(self, guild):
        if self.is_ready() and guild.id == self.target:
            await self.sync_commands()

    async def on_guild_remove(self, guild):
        if guild.id == self.target:
            self.synced = False
            self.report("wait", "‘서버에 초대’를 눌러 검색 봇을 다시 초대해 주세요.")
        elif not self.target and not self.guilds:
            self.report("wait", "‘서버에 초대’를 누르고 디스코드에서 승인해 주세요.")

    async def on_disconnect(self):
        if not self.is_closed():
            self.report("busy", "연결을 복구하고 있어요. 인터넷 연결을 확인해 주세요.")

    async def on_error(self, event, *args, **kwargs):
        self.report("warning", "일부 요청을 처리하지 못했어요. 연결과 채널 권한을 확인해 주세요.")

    async def sync_commands(self):
        async with self.sync_lock:
            guild = self.get_guild(self.target) if self.target else None
            if self.target and guild is None:
                self.report("wait", "‘서버에 초대’를 누르고 디스코드에서 승인해 주세요.")
                return
            if not self.synced:
                self.report("busy", "/캐릭터검색을 등록하고 있어요.")
                try:
                    # 이 앱의 다른 명령어를 보존하고 하나만 등록/갱신한다.
                    if self.target:
                        await self.http.upsert_guild_command(self.user.id, self.target, self.payload())
                    else:
                        await self.http.upsert_global_command(self.user.id, self.payload())
                except (TimeoutError, OSError, discord.HTTPException):
                    self.report(
                        "warning",
                        "명령어 등록을 다시 시도할게요. 봇 초대와 앱 명령어 권한을 확인해 주세요.",
                    )
                    return
                self.synced = True
            if not guild and not self.guilds:
                self.report("wait", "‘서버에 초대’를 누르고 디스코드에서 승인해 주세요.")
                return
            where = guild.name[:25] if guild else "전체 서버"
            self.report("online", where + "  ·  디스코드에서 /캐릭터검색을 사용할 수 있어요.")

    @ac.rename(name="캐릭터명")
    @ac.describe(name="검색할 캐릭터의 정확한 이름을 직접 입력하세요.")
    async def search_command(self, i: discord.Interaction, name: ac.Range[str, 1, 24]):
        await self.handle(i, name)

    async def on_interaction(self, i):
        if i.type is not discord.InteractionType.component:
            return
        data = i.data or {}
        ident = data.get("custom_id", "")
        if not ident.startswith("loa1:"):
            return
        bits = ident.split(":")
        combined = len(bits) == 7 and bits[-1] == "one"
        if combined:
            bits.pop()
        if (
            len(bits) != 6
            or bits[2] not in ("select", "prev", "next", "scope", "layout")
            or not bits[4].isdigit()
            or bits[5] not in ("0", "1")
        ):
            return await private(i, "/캐릭터검색으로 새 카드를 열어 주세요.")
        _, owner, action, name, index, scope = bits
        if owner != str(i.user.id):
            return await private(
                i, "검색한 분만 이 카드를 바꿀 수 있어요. /캐릭터검색으로 새 카드를 열어 주세요."
            )
        if action == "select":
            name = (data.get("values") or [""])[0]
        await self.handle(
            i,
            name,
            int(index) if action in ("prev", "next", "layout") else None,
            scope == "1",
            update=True,
            combined=combined,
        )

    async def handle(self, i, name, index=None, all_servers=False, update=False, combined=False):
        try:
            name = character_name(name)
        except UserError as e:
            return await private(i, str(e))
        if self.target and self.target != i.guild_id:
            return await private(i, "검색 봇에 설정된 서버에서 이용해 주세요.")
        uid = i.user.id
        if uid in self.busy:
            return await private(i, "이전 검색이 진행 중이에요. 잠시만 기다려 주세요.")
        if len(self.busy) >= 5:
            return await private(i, "검색 요청이 많아요. 잠시 후 다시 시도해 주세요.")
        self.busy.add(uid)
        try:
            await i.response.defer(thinking=not update)
            page = await self.loa.search(name, index, all_servers)
            await self.present(i, page, combined=combined)
        except Exception as error:  # noqa: BLE001 - 외부 오류 상세를 공개하지 않는다.
            text = (
                str(error)
                if isinstance(error, UserError)
                else "검색 결과를 표시하지 못했어요. 잠시 후 다시 시도해 주세요."
            )
            if not i.response.is_done():
                await private(i, text)
            elif update:
                await i.followup.send(text, ephemeral=True, allowed_mentions=NO_PINGS)
            else:
                await i.edit_original_response(content=text, allowed_mentions=NO_PINGS)
        finally:
            self.busy.discard(uid)

    async def present(self, i, page, *, combined=False):
        desc = describe(page)
        summary, _, roster = desc.partition("\n\n")
        current = getattr(i, "message", None)
        is_v2 = bool(getattr(getattr(current, "flags", None), "components_v2", False))
        notice = "장비 목록을 불러오지 못해 프로필과 원정대만 표시했어요." if page.missing_gear else None

        async def send(images, *, legacy=False):
            if len(images) == 2:
                media = (("character.png", summary), ("expedition.png", roster))
            else:
                media = (("lostark.png", desc),)
            view = controls(page, i.user.id, combined=combined, media=media, notice=notice, legacy=legacy)
            with ExitStack() as stack:
                files = [
                    stack.enter_context(
                        closing(discord.File(io.BytesIO(blob), filename=name, description=alt[:1024]))
                    )
                    for blob, (name, alt) in zip(images, media, strict=True)
                ]
                await i.edit_original_response(
                    content=notice if legacy else None,
                    embeds=[],
                    attachments=files,
                    view=view,
                    allowed_mentions=NO_PINGS,
                )

        if not i.guild_id or i.app_permissions.attach_files:
            try:
                pictures = await self.loa.pictures(page)
                images = await asyncio.to_thread(render_reply, page, pictures, combined)
            except Exception:  # noqa: BLE001 - 이미지 처리 오류는 텍스트로 대체한다.
                self.report(
                    "warning",
                    "카드를 만들 수 없어 검색 결과를 글로 표시했어요. fonts 폴더를 확인해 주세요.",
                )
            else:
                try:
                    await send(images)
                    return
                except discord.HTTPException as error:
                    if error.code == 50035 and not is_v2:
                        # 구성 요소 형식이 거부된 경우 기존 첨부 방식으로 한 장을 보낸다.
                        full = (
                            images
                            if combined
                            else await asyncio.to_thread(render_reply, page, pictures, True)
                        )
                        try:
                            await send(full, legacy=True)
                            return
                        except discord.HTTPException as fallback:
                            if fallback.code not in (50013, 40005, 50045, 50035):
                                raise
                    elif error.code not in (50013, 40005, 50045):
                        raise

        # V2 플래그가 설정된 메시지는 텍스트 대체 표시에도 구성 요소를 사용한다.
        text = desc[:1950]
        view = controls(page, i.user.id, combined=combined, notice=text, legacy=not is_v2)
        await i.edit_original_response(
            content=None if is_v2 else text, embeds=[], attachments=[], view=view, allowed_mentions=NO_PINGS
        )
