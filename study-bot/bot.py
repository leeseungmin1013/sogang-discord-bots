import logging

import discord
from discord import app_commands
from discord.ext import commands

import config
from study_db import StudyDatabase
from study_service import JoinStudyView, StudyService, truncate


logging.basicConfig(level=logging.INFO)

intents = discord.Intents.default()
intents.members = True


class StudyBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)
        self.db = StudyDatabase(config.DATABASE_PATH)
        self.study_service = StudyService(self.db, config.STUDY_CATEGORY_NAME)

    async def setup_hook(self):
        await self.db.init()
        self.add_view(JoinStudyView(self.db, self.study_service))
        if config.SYNC_COMMANDS_ON_START:
            synced = await self.tree.sync()
            logging.info("Synced %s slash commands", len(synced))
        self.guild_commands_synced = False


bot = StudyBot()


def is_study_manager(interaction, study):
    if interaction.user.id == study.owner_id:
        return True
    permissions = getattr(interaction.user, "guild_permissions", None)
    return bool(permissions and (permissions.manage_channels or permissions.manage_guild))


async def resolve_study(interaction, study_id):
    if study_id:
        return await bot.db.get_study(study_id)
    if interaction.guild and interaction.channel:
        return await bot.db.get_study_by_channel(interaction.guild.id, interaction.channel.id)
    return None


@bot.event
async def on_ready():
    logging.info("Study bot logged in as %s (%s)", bot.user, bot.user.id)
    if bot.guild_commands_synced:
        return

    for guild in bot.guilds:
        try:
            target = discord.Object(id=guild.id)
            bot.tree.copy_global_to(guild=target)
            synced = await bot.tree.sync(guild=target)
            logging.info("Synced %s guild slash commands for %s (%s)", len(synced), guild.name, guild.id)
        except discord.DiscordException:
            logging.exception("Failed to sync guild slash commands for %s (%s)", guild.name, guild.id)
    bot.guild_commands_synced = True


@bot.tree.command(name="스터디생성", description="비공개 스터디 채널과 모집글을 생성합니다.")
@app_commands.describe(
    이름="스터디 이름",
    설명="모집글에 표시할 설명",
    정원="최대 참가자 수. 비워두면 제한 없음",
    모집채널="모집글을 올릴 채널. 비워두면 현재 채널",
)
async def create_study(
    interaction: discord.Interaction,
    이름: str,
    설명: str = "",
    정원: app_commands.Range[int, 1, 200] | None = None,
    모집채널: discord.TextChannel | None = None,
):
    if not interaction.guild:
        await interaction.response.send_message("서버 안에서만 사용할 수 있어요.", ephemeral=True)
        return

    recruit_channel = 모집채널 or interaction.channel
    if not isinstance(recruit_channel, discord.TextChannel):
        await interaction.response.send_message("모집글은 텍스트 채널에만 올릴 수 있어요.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True, thinking=True)

    try:
        study, channel, role = await bot.study_service.create_study(
            interaction=interaction,
            name=truncate(이름, 80),
            description=truncate(설명, 1000),
            max_members=정원,
            recruit_channel=recruit_channel,
        )
        member_count = await bot.db.count_members(study.study_id)
        recruit_message = await recruit_channel.send(
            embed=bot.study_service.recruit_embed(study, member_count),
            view=JoinStudyView(bot.db, bot.study_service),
        )
        await bot.db.set_recruit_message(study.study_id, recruit_channel.id, recruit_message.id)
        study = await bot.db.get_study(study.study_id)
        await recruit_message.edit(embed=bot.study_service.recruit_embed(study, member_count))
    except discord.Forbidden:
        await interaction.followup.send(
            "권한이 부족해서 스터디를 만들지 못했어요. Manage Channels, Manage Roles 권한과 봇 역할 순서를 확인해주세요.",
            ephemeral=True,
        )
        return
    except discord.DiscordException as error:
        logging.exception("Failed to create study")
        await interaction.followup.send(f"Discord 처리 중 오류가 났어요: `{error}`", ephemeral=True)
        return

    await interaction.followup.send(
        f"스터디를 만들었어요.\n"
        f"- Study ID: `{study.study_id}`\n"
        f"- 채널: {channel.mention}\n"
        f"- 모집글: {recruit_message.jump_url}",
        ephemeral=True,
    )


@bot.tree.command(name="스터디목록", description="현재 서버의 스터디 목록을 봅니다.")
@app_commands.describe(종료포함="종료된 스터디까지 표시할지 선택합니다.")
async def list_studies(interaction: discord.Interaction, 종료포함: bool = False):
    if not interaction.guild:
        await interaction.response.send_message("서버 안에서만 사용할 수 있어요.", ephemeral=True)
        return

    studies = await bot.db.list_studies(interaction.guild.id, include_ended=종료포함)
    if not studies:
        await interaction.response.send_message("아직 등록된 스터디가 없어요.", ephemeral=True)
        return

    lines = []
    for study in studies[:20]:
        count = await bot.db.count_members(study.study_id)
        max_text = str(study.max_members) if study.max_members else "제한 없음"
        lines.append(
            f"- `{study.study_id}` **{study.name}** / {study.status} / {count}/{max_text} / <#{study.channel_id}>"
        )
    if len(studies) > 20:
        lines.append(f"...외 {len(studies) - 20}개")

    await interaction.response.send_message("\n".join(lines), ephemeral=True)


@bot.tree.command(name="스터디정보", description="스터디 상세 정보를 봅니다.")
@app_commands.describe(study_id="스터디 ID. 비워두면 현재 스터디 채널 기준")
async def study_info(interaction: discord.Interaction, study_id: str = ""):
    if not interaction.guild:
        await interaction.response.send_message("서버 안에서만 사용할 수 있어요.", ephemeral=True)
        return

    study = await resolve_study(interaction, study_id.strip())
    if not study:
        await interaction.response.send_message("스터디를 찾지 못했어요.", ephemeral=True)
        return
    members = await bot.db.list_member_details(study.study_id)
    await interaction.response.send_message(
        embed=await bot.study_service.study_detail_embed(
            interaction.guild,
            study,
            members,
            title=f"스터디 정보: {study.name}",
        ),
        ephemeral=True,
    )


async def handle_recreate_study_invite(interaction, study_id="", 모집채널=None):
    if not interaction.guild:
        await interaction.response.send_message("서버 안에서만 사용할 수 있어요.", ephemeral=True)
        return

    study = await resolve_study(interaction, study_id.strip())
    if not study:
        await interaction.response.send_message("스터디를 찾지 못했어요.", ephemeral=True)
        return
    if not is_study_manager(interaction, study):
        await interaction.response.send_message("방장 또는 관리자만 모집글을 다시 만들 수 있어요.", ephemeral=True)
        return
    if study.status == "ended":
        await interaction.response.send_message("종료된 스터디는 모집글을 다시 만들 수 없어요.", ephemeral=True)
        return

    recruit_channel = 모집채널
    if recruit_channel is None and study.recruit_channel_id:
        channel = interaction.guild.get_channel(study.recruit_channel_id)
        if isinstance(channel, discord.TextChannel):
            recruit_channel = channel
    if recruit_channel is None and isinstance(interaction.channel, discord.TextChannel):
        recruit_channel = interaction.channel
    if recruit_channel is None:
        await interaction.response.send_message("모집글을 올릴 텍스트 채널을 찾지 못했어요.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        updated, recruit_message = await bot.study_service.recreate_recruit_message(
            bot,
            study,
            recruit_channel,
        )
    except discord.Forbidden:
        await interaction.followup.send("모집글을 올릴 권한이 부족해요. Send Messages, Embed Links 권한을 확인해주세요.", ephemeral=True)
        return
    except discord.DiscordException as error:
        logging.exception("Failed to recreate recruit message")
        await interaction.followup.send(f"모집글 재생성 중 오류가 났어요: `{error}`", ephemeral=True)
        return
    except ValueError as error:
        await interaction.followup.send(str(error), ephemeral=True)
        return

    await interaction.followup.send(
        f"`{updated.name}` 모집글을 다시 만들었어요.\n"
        f"- 채널: {recruit_channel.mention}\n"
        f"- 모집글: {recruit_message.jump_url}",
        ephemeral=True,
    )


@bot.tree.command(name="스터디초대재생성", description="기존 스터디의 모집글을 다시 생성합니다.")
@app_commands.describe(
    study_id="스터디 ID. 비워두면 현재 스터디 채널 기준",
    모집채널="새 모집글을 올릴 채널. 비워두면 기존 모집 채널 또는 현재 채널",
)
async def recreate_study_invite(
    interaction: discord.Interaction,
    study_id: str = "",
    모집채널: discord.TextChannel | None = None,
):
    await handle_recreate_study_invite(interaction, study_id, 모집채널)


@bot.tree.command(name="스터디초대", description="기존 스터디의 모집글을 다시 생성합니다.")
@app_commands.describe(
    study_id="스터디 ID. 비워두면 현재 스터디 채널 기준",
    모집채널="새 모집글을 올릴 채널. 비워두면 기존 모집 채널 또는 현재 채널",
)
async def recreate_study_invite_short(
    interaction: discord.Interaction,
    study_id: str = "",
    모집채널: discord.TextChannel | None = None,
):
    await handle_recreate_study_invite(interaction, study_id, 모집채널)


@bot.tree.command(name="스터디수정", description="스터디 이름, 설명, 정원을 수정합니다.")
@app_commands.describe(
    study_id="스터디 ID. 비워두면 현재 스터디 채널 기준",
    이름="새 스터디 이름",
    설명="새 스터디 설명",
    정원="새 최대 참가자 수",
    정원제한없음="정원을 제한 없음으로 바꿉니다.",
)
async def edit_study(
    interaction: discord.Interaction,
    study_id: str = "",
    이름: str | None = None,
    설명: str | None = None,
    정원: app_commands.Range[int, 1, 200] | None = None,
    정원제한없음: bool = False,
):
    if not interaction.guild:
        await interaction.response.send_message("서버 안에서만 사용할 수 있어요.", ephemeral=True)
        return

    study = await resolve_study(interaction, study_id.strip())
    if not study:
        await interaction.response.send_message("스터디를 찾지 못했어요.", ephemeral=True)
        return
    if not is_study_manager(interaction, study):
        await interaction.response.send_message("방장 또는 관리자만 스터디 정보를 수정할 수 있어요.", ephemeral=True)
        return
    if study.status == "ended":
        await interaction.response.send_message("종료된 스터디는 수정할 수 없어요.", ephemeral=True)
        return
    if 정원 is not None and 정원제한없음:
        await interaction.response.send_message("정원과 정원제한없음은 둘 중 하나만 선택해주세요.", ephemeral=True)
        return

    new_name = truncate(이름.strip(), 80) if 이름 and 이름.strip() else None
    new_description = truncate(설명.strip(), 1000) if 설명 is not None else None
    new_max_members = "unchanged"
    if 정원제한없음:
        new_max_members = None
    elif 정원 is not None:
        member_count = await bot.db.count_members(study.study_id)
        if 정원 < member_count:
            await interaction.response.send_message(
                f"현재 참가자가 {member_count}명이라 정원을 {정원}명으로 줄일 수 없어요.",
                ephemeral=True,
            )
            return
        new_max_members = 정원

    if new_name is None and new_description is None and new_max_members == "unchanged":
        await interaction.response.send_message("바꿀 정보를 하나 이상 입력해주세요.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    updated = await bot.study_service.update_study_info(
        bot,
        interaction.guild,
        study,
        name=new_name,
        description=new_description,
        max_members=new_max_members,
    )
    member_count = await bot.db.count_members(updated.study_id)
    await interaction.followup.send(
        f"`{updated.name}` 스터디 정보를 수정했어요.",
        embed=bot.study_service.study_embed(updated, member_count, title=f"수정된 스터디: {updated.name}"),
        ephemeral=True,
    )


@bot.tree.command(name="스터디마감", description="스터디 모집을 마감합니다. 채널은 유지됩니다.")
@app_commands.describe(study_id="스터디 ID. 비워두면 현재 스터디 채널 기준")
async def close_study(interaction: discord.Interaction, study_id: str = ""):
    study = await resolve_study(interaction, study_id.strip())
    if not study:
        await interaction.response.send_message("스터디를 찾지 못했어요.", ephemeral=True)
        return
    if not is_study_manager(interaction, study):
        await interaction.response.send_message("방장 또는 관리자만 마감할 수 있어요.", ephemeral=True)
        return
    if study.status != "open":
        await interaction.response.send_message("이미 모집 중 상태가 아니에요.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    updated = await bot.study_service.close_study(bot, study)
    await interaction.followup.send(f"`{updated.name}` 모집을 마감했어요.", ephemeral=True)


@bot.tree.command(name="스터디종료", description="스터디 채널과 역할을 정리하고 종료합니다.")
@app_commands.describe(study_id="스터디 ID. 비워두면 현재 스터디 채널 기준")
async def end_study(interaction: discord.Interaction, study_id: str = ""):
    if not interaction.guild:
        await interaction.response.send_message("서버 안에서만 사용할 수 있어요.", ephemeral=True)
        return

    study = await resolve_study(interaction, study_id.strip())
    if not study:
        await interaction.response.send_message("스터디를 찾지 못했어요.", ephemeral=True)
        return
    if not is_study_manager(interaction, study):
        await interaction.response.send_message("방장 또는 관리자만 종료할 수 있어요.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    await bot.study_service.end_study(bot, interaction.guild, study)
    await interaction.followup.send(f"`{study.name}` 스터디를 종료하고 채널/역할 정리를 시도했어요.", ephemeral=True)


@bot.tree.command(name="스터디탈퇴", description="참가 중인 스터디에서 탈퇴합니다.")
@app_commands.describe(study_id="스터디 ID. 비워두면 현재 스터디 채널 기준")
async def leave_study(interaction: discord.Interaction, study_id: str = ""):
    if not interaction.guild:
        await interaction.response.send_message("서버 안에서만 사용할 수 있어요.", ephemeral=True)
        return

    study = await resolve_study(interaction, study_id.strip())
    if not study:
        await interaction.response.send_message("스터디를 찾지 못했어요.", ephemeral=True)
        return
    await bot.study_service.leave_study(interaction, study)


@bot.tree.command(name="스터디동기화", description="관리자용: slash command를 다시 동기화합니다.")
async def sync_commands(interaction: discord.Interaction):
    permissions = getattr(interaction.user, "guild_permissions", None)
    if not permissions or not permissions.manage_guild:
        await interaction.response.send_message("서버 관리 권한이 필요합니다.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    synced = await bot.tree.sync()
    await interaction.followup.send(f"Slash command {len(synced)}개를 동기화했어요.", ephemeral=True)


def main():
    if not config.DISCORD_TOKEN:
        raise RuntimeError("DISCORD_TOKEN environment variable is not set.")
    bot.run(config.DISCORD_TOKEN)


if __name__ == "__main__":
    main()
