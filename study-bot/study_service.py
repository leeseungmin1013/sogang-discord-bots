import re

import discord


MAX_MEMBER_LINES_IN_EMBED = 20


def sanitize_channel_name(name):
    value = name.strip().lower()
    value = re.sub(r"\s+", "-", value)
    value = re.sub(r"[^0-9a-z가-힣_-]+", "", value)
    value = value.strip("-_")
    return value[:80] or "study"


def truncate(value, limit):
    value = value or ""
    return value if len(value) <= limit else value[: limit - 1] + "…"


def format_joined_date(value):
    if not value:
        return "참여일 알 수 없음"
    return value[:10]


class StudyService:
    def __init__(self, db, category_name):
        self.db = db
        self.category_name = category_name

    async def ensure_category(self, guild):
        existing = discord.utils.get(guild.categories, name=self.category_name)
        if existing:
            return existing

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                manage_channels=True,
                manage_roles=True,
                send_messages=True,
                read_message_history=True,
            ),
        }
        return await guild.create_category(
            self.category_name,
            overwrites=overwrites,
            reason="Study bot private study category",
        )

    async def create_study(self, *, interaction, name, description, max_members, recruit_channel):
        guild = interaction.guild
        owner = interaction.user
        if guild is None:
            raise ValueError("서버 안에서만 사용할 수 있어요.")

        category = await self.ensure_category(guild)
        safe_name = sanitize_channel_name(name)
        role_name = f"study-{safe_name}"[:90]
        channel_name = f"study-{safe_name}"[:95]

        role = await guild.create_role(
            name=role_name,
            mentionable=False,
            reason=f"Study role created by {owner}",
        )
        await owner.add_roles(role, reason="Study owner role")

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            role: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
            ),
            owner: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_messages=True,
            ),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_roles=True,
            ),
        }
        channel = await guild.create_text_channel(
            channel_name,
            category=category,
            overwrites=overwrites,
            topic=f"Study: {name} / owner: {owner.id}",
            reason=f"Study channel created by {owner}",
        )

        study = await self.db.create_study(
            guild_id=guild.id,
            owner_id=owner.id,
            name=name,
            description=description or "",
            max_members=max_members,
            category_id=category.id,
            channel_id=channel.id,
            role_id=role.id,
            recruit_channel_id=recruit_channel.id,
        )

        await channel.send(
            f"{owner.mention} 스터디 채널이 만들어졌어요.\n"
            f"모집글에서 참가한 멤버만 이 채널을 볼 수 있습니다."
        )
        return study, channel, role

    def study_embed(self, study, member_count, *, title=None):
        status_labels = {
            "open": "모집 중",
            "closed": "모집 마감",
            "ended": "종료됨",
        }
        max_text = str(study.max_members) if study.max_members else "제한 없음"
        embed = discord.Embed(
            title=title or study.name,
            description=study.description or "설명 없음",
            color=0x3B82F6 if study.status == "open" else 0x64748B,
        )
        embed.add_field(name="상태", value=status_labels.get(study.status, study.status), inline=True)
        embed.add_field(name="참가자", value=f"{member_count} / {max_text}", inline=True)
        embed.add_field(name="방장", value=f"<@{study.owner_id}>", inline=True)
        embed.add_field(name="채널", value=f"<#{study.channel_id}>", inline=True)
        embed.set_footer(text=f"Study ID: {study.study_id}")
        return embed

    def recruit_embed(self, study, member_count):
        title = f"스터디 모집: {study.name}"
        embed = self.study_embed(study, member_count, title=title)
        if study.status == "open":
            embed.add_field(name="참가 방법", value="아래 참가하기 버튼을 누르면 비공개 채널이 열립니다.", inline=False)
        elif study.status == "closed":
            embed.add_field(name="안내", value="모집이 마감된 스터디입니다.", inline=False)
        else:
            embed.add_field(name="안내", value="종료된 스터디입니다.", inline=False)
        return embed

    async def study_detail_embed(self, guild, study, members, *, title=None):
        embed = self.study_embed(study, len(members), title=title)
        member_lines = []

        for index, member_info in enumerate(members[:MAX_MEMBER_LINES_IN_EMBED], start=1):
            user_id = member_info["user_id"]
            member = guild.get_member(user_id)
            if member is None:
                try:
                    member = await guild.fetch_member(user_id)
                except discord.DiscordException:
                    member = None

            label = member.mention if member else f"알 수 없는 사용자 (`{user_id}`)"
            role_label = "방장" if user_id == study.owner_id else "참가자"
            joined_at = format_joined_date(member_info.get("joined_at"))
            member_lines.append(f"{index}. {label} · {role_label} · {joined_at}")

        if not member_lines:
            member_lines.append("아직 참가자가 없어요.")
        if len(members) > MAX_MEMBER_LINES_IN_EMBED:
            member_lines.append(f"...외 {len(members) - MAX_MEMBER_LINES_IN_EMBED}명")

        embed.add_field(name="참여 멤버", value="\n".join(member_lines), inline=False)
        if study.recruit_channel_id and study.recruit_message_id:
            embed.add_field(
                name="모집글",
                value=f"<#{study.recruit_channel_id}> / 메시지 ID `{study.recruit_message_id}`",
                inline=False,
            )
        return embed

    async def refresh_recruit_message(self, bot, study):
        if not study.recruit_channel_id or not study.recruit_message_id:
            return

        channel = bot.get_channel(study.recruit_channel_id)
        if channel is None:
            try:
                channel = await bot.fetch_channel(study.recruit_channel_id)
            except discord.DiscordException:
                return

        try:
            message = await channel.fetch_message(study.recruit_message_id)
        except discord.DiscordException:
            return

        member_count = await self.db.count_members(study.study_id)
        view = None if study.status != "open" else JoinStudyView(self.db, self)
        await message.edit(embed=self.recruit_embed(study, member_count), view=view)

    async def recreate_recruit_message(self, bot, study, recruit_channel):
        if study.status == "ended":
            raise ValueError("종료된 스터디는 모집글을 다시 만들 수 없어요.")

        old_message = None
        if study.recruit_channel_id and study.recruit_message_id:
            old_channel = bot.get_channel(study.recruit_channel_id)
            if old_channel is None:
                try:
                    old_channel = await bot.fetch_channel(study.recruit_channel_id)
                except discord.DiscordException:
                    old_channel = None

            if old_channel is not None:
                try:
                    old_message = await old_channel.fetch_message(study.recruit_message_id)
                except discord.DiscordException:
                    old_message = None

        member_count = await self.db.count_members(study.study_id)
        view = None if study.status != "open" else JoinStudyView(self.db, self)
        new_message = await recruit_channel.send(embed=self.recruit_embed(study, member_count), view=view)
        await self.db.set_recruit_message(study.study_id, recruit_channel.id, new_message.id)

        if old_message is not None and old_message.id != new_message.id:
            try:
                await old_message.edit(
                    content=f"새 모집글이 만들어졌어요: {new_message.jump_url}",
                    view=None,
                )
            except discord.DiscordException:
                pass

        return await self.db.get_study(study.study_id), new_message

    async def update_study_info(self, bot, guild, study, *, name=None, description=None, max_members="unchanged"):
        updated = await self.db.update_study_info(
            study.study_id,
            name=name,
            description=description,
            max_members=max_members,
        )

        if name:
            safe_name = sanitize_channel_name(name)
            channel = guild.get_channel(study.channel_id)
            if channel is not None:
                try:
                    await channel.edit(
                        name=f"study-{safe_name}"[:95],
                        topic=f"Study: {name} / owner: {study.owner_id}",
                        reason="Study info updated",
                    )
                except discord.DiscordException:
                    pass

            role = guild.get_role(study.role_id)
            if role is not None:
                try:
                    await role.edit(name=f"study-{safe_name}"[:90], reason="Study info updated")
                except discord.DiscordException:
                    pass

        await self.refresh_recruit_message(bot, updated)
        return updated

    async def join_study_from_message(self, interaction):
        if not interaction.guild or not interaction.message:
            await interaction.response.send_message("서버 모집글에서만 사용할 수 있어요.", ephemeral=True)
            return

        study = await self.db.get_study_by_recruit_message(
            interaction.guild.id,
            interaction.message.id,
        )
        if not study:
            await interaction.response.send_message("이 모집글과 연결된 스터디를 찾지 못했어요.", ephemeral=True)
            return

        role = interaction.guild.get_role(study.role_id)
        channel = interaction.guild.get_channel(study.channel_id)
        if role is None or channel is None:
            await interaction.response.send_message(
                "스터디 역할이나 채널이 사라져서 참가할 수 없어요. 관리자에게 알려주세요.",
                ephemeral=True,
            )
            return

        result = await self.db.add_member_if_open(study.study_id, interaction.user.id)
        if result == "missing":
            await interaction.response.send_message("스터디를 찾지 못했어요.", ephemeral=True)
            return
        if result == "closed":
            await interaction.response.send_message("모집이 마감된 스터디입니다.", ephemeral=True)
            return
        if result == "full":
            await interaction.response.send_message("정원이 가득 찼어요.", ephemeral=True)
            return
        if result == "already":
            await interaction.user.add_roles(role, reason="Study role repair")
            await interaction.response.send_message(f"이미 참가한 스터디예요. 채널: {channel.mention}", ephemeral=True)
            return

        try:
            await interaction.user.add_roles(role, reason="Study joined")
        except discord.DiscordException:
            await self.db.remove_member(study.study_id, interaction.user.id)
            await interaction.response.send_message(
                "역할 부여에 실패했어요. 봇 역할 순서와 Manage Roles 권한을 확인해주세요.",
                ephemeral=True,
            )
            return

        updated = await self.db.get_study(study.study_id)
        await self.refresh_recruit_message(interaction.client, updated)
        await interaction.response.send_message(f"참가 완료! 비공개 채널이 열렸어요: {channel.mention}", ephemeral=True)

    async def leave_study(self, interaction, study):
        if interaction.user.id == study.owner_id:
            await interaction.response.send_message("방장은 스터디를 탈퇴할 수 없어요. 먼저 종료해주세요.", ephemeral=True)
            return

        role = interaction.guild.get_role(study.role_id)
        removed = await self.db.remove_member(study.study_id, interaction.user.id)
        if role is not None:
            try:
                await interaction.user.remove_roles(role, reason="Study left")
            except discord.DiscordException:
                pass

        if not removed:
            await interaction.response.send_message("참가 중인 스터디가 아니에요.", ephemeral=True)
            return

        updated = await self.db.get_study(study.study_id)
        await self.refresh_recruit_message(interaction.client, updated)
        await interaction.response.send_message(f"`{study.name}` 스터디에서 탈퇴했어요.", ephemeral=True)

    async def close_study(self, bot, study):
        updated = await self.db.close_study(study.study_id)
        await self.refresh_recruit_message(bot, updated)
        return updated

    async def end_study(self, bot, guild, study):
        updated = await self.db.end_study(study.study_id)
        await self.refresh_recruit_message(bot, updated)

        channel = guild.get_channel(study.channel_id)
        if channel is not None:
            try:
                await channel.delete(reason="Study ended")
            except discord.DiscordException:
                pass

        role = guild.get_role(study.role_id)
        if role is not None:
            try:
                await role.delete(reason="Study ended")
            except discord.DiscordException:
                pass
        return updated


class JoinStudyView(discord.ui.View):
    def __init__(self, db, service):
        super().__init__(timeout=None)
        self.db = db
        self.service = service

    @discord.ui.button(label="참가하기", style=discord.ButtonStyle.green, custom_id="study:join")
    async def join(self, interaction, button):
        await self.service.join_study_from_message(interaction)
