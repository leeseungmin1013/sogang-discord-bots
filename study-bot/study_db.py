import asyncio
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import aiosqlite


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_study_id():
    return uuid.uuid4().hex[:10]


@dataclass(slots=True)
class Study:
    study_id: str
    guild_id: int
    owner_id: int
    name: str
    description: str
    max_members: int | None
    status: str
    recruit_channel_id: int | None
    recruit_message_id: int | None
    category_id: int | None
    channel_id: int
    role_id: int
    created_at: str
    closed_at: str | None
    ended_at: str | None


class StudyDatabase:
    def __init__(self, path):
        self.path = str(path)
        self._write_lock = asyncio.Lock()

    async def init(self):
        async with aiosqlite.connect(self.path, timeout=30) as db:
            await db.execute("pragma journal_mode = wal")
            await db.execute("pragma foreign_keys = on")
            await db.execute(
                """
                create table if not exists studies (
                  study_id text primary key,
                  guild_id integer not null,
                  owner_id integer not null,
                  name text not null,
                  description text,
                  max_members integer,
                  status text not null default 'open',
                  recruit_channel_id integer,
                  recruit_message_id integer,
                  category_id integer,
                  channel_id integer not null,
                  role_id integer not null,
                  created_at text not null,
                  closed_at text,
                  ended_at text
                )
                """
            )
            await db.execute(
                """
                create table if not exists members (
                  study_id text not null,
                  user_id integer not null,
                  joined_at text not null,
                  primary key (study_id, user_id),
                  foreign key (study_id) references studies(study_id)
                )
                """
            )
            await db.execute(
                "create index if not exists studies_guild_status_idx on studies (guild_id, status)"
            )
            await db.execute(
                "create index if not exists studies_recruit_message_idx on studies (guild_id, recruit_message_id)"
            )
            await db.execute("create index if not exists members_study_idx on members (study_id)")
            await db.commit()

    async def _connect(self):
        db = await aiosqlite.connect(self.path, timeout=30)
        db.row_factory = aiosqlite.Row
        await db.execute("pragma foreign_keys = on")
        return db

    def _study_from_row(self, row):
        if not row:
            return None
        return Study(
            study_id=row["study_id"],
            guild_id=row["guild_id"],
            owner_id=row["owner_id"],
            name=row["name"],
            description=row["description"] or "",
            max_members=row["max_members"],
            status=row["status"],
            recruit_channel_id=row["recruit_channel_id"],
            recruit_message_id=row["recruit_message_id"],
            category_id=row["category_id"],
            channel_id=row["channel_id"],
            role_id=row["role_id"],
            created_at=row["created_at"],
            closed_at=row["closed_at"],
            ended_at=row["ended_at"],
        )

    async def create_study(
        self,
        *,
        guild_id,
        owner_id,
        name,
        description,
        max_members,
        category_id,
        channel_id,
        role_id,
        recruit_channel_id=None,
        recruit_message_id=None,
    ):
        study_id = new_study_id()
        created_at = now_iso()
        async with self._write_lock:
            db = await self._connect()
            try:
                await db.execute(
                    """
                    insert into studies (
                      study_id, guild_id, owner_id, name, description, max_members, status,
                      recruit_channel_id, recruit_message_id, category_id, channel_id, role_id,
                      created_at
                    )
                    values (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        study_id,
                        int(guild_id),
                        int(owner_id),
                        name,
                        description,
                        max_members,
                        recruit_channel_id,
                        recruit_message_id,
                        category_id,
                        channel_id,
                        role_id,
                        created_at,
                    ),
                )
                await db.execute(
                    "insert into members (study_id, user_id, joined_at) values (?, ?, ?)",
                    (study_id, int(owner_id), created_at),
                )
                await db.commit()
            finally:
                await db.close()
        return await self.get_study(study_id)

    async def set_recruit_message(self, study_id, recruit_channel_id, recruit_message_id):
        async with self._write_lock:
            db = await self._connect()
            try:
                await db.execute(
                    """
                    update studies
                    set recruit_channel_id = ?, recruit_message_id = ?
                    where study_id = ?
                    """,
                    (int(recruit_channel_id), int(recruit_message_id), study_id),
                )
                await db.commit()
            finally:
                await db.close()

    async def get_study(self, study_id):
        db = await self._connect()
        try:
            cursor = await db.execute("select * from studies where study_id = ?", (study_id,))
            row = await cursor.fetchone()
        finally:
            await db.close()
        return self._study_from_row(row)

    async def get_study_by_channel(self, guild_id, channel_id):
        db = await self._connect()
        try:
            cursor = await db.execute(
                "select * from studies where guild_id = ? and channel_id = ? and status != 'ended'",
                (int(guild_id), int(channel_id)),
            )
            row = await cursor.fetchone()
        finally:
            await db.close()
        return self._study_from_row(row)

    async def get_study_by_recruit_message(self, guild_id, message_id):
        db = await self._connect()
        try:
            cursor = await db.execute(
                """
                select * from studies
                where guild_id = ? and recruit_message_id = ? and status != 'ended'
                """,
                (int(guild_id), int(message_id)),
            )
            row = await cursor.fetchone()
        finally:
            await db.close()
        return self._study_from_row(row)

    async def list_studies(self, guild_id, include_ended=False):
        where = "guild_id = ?"
        params = [int(guild_id)]
        if not include_ended:
            where += " and status != 'ended'"
        db = await self._connect()
        try:
            cursor = await db.execute(
                f"select * from studies where {where} order by created_at desc",
                params,
            )
            rows = await cursor.fetchall()
        finally:
            await db.close()
        return [self._study_from_row(row) for row in rows]

    async def update_study_info(self, study_id, *, name=None, description=None, max_members="unchanged"):
        sets = []
        params = []
        if name is not None:
            sets.append("name = ?")
            params.append(name)
        if description is not None:
            sets.append("description = ?")
            params.append(description)
        if max_members != "unchanged":
            sets.append("max_members = ?")
            params.append(max_members)

        if not sets:
            return await self.get_study(study_id)

        async with self._write_lock:
            db = await self._connect()
            try:
                params.append(study_id)
                await db.execute(
                    f"update studies set {', '.join(sets)} where study_id = ?",
                    params,
                )
                await db.commit()
            finally:
                await db.close()
        return await self.get_study(study_id)

    async def count_members(self, study_id):
        db = await self._connect()
        try:
            cursor = await db.execute(
                "select count(*) as count from members where study_id = ?",
                (study_id,),
            )
            row = await cursor.fetchone()
        finally:
            await db.close()
        return int(row["count"])

    async def list_members(self, study_id):
        db = await self._connect()
        try:
            cursor = await db.execute(
                "select user_id from members where study_id = ? order by joined_at",
                (study_id,),
            )
            rows = await cursor.fetchall()
        finally:
            await db.close()
        return [int(row["user_id"]) for row in rows]

    async def list_member_details(self, study_id):
        db = await self._connect()
        try:
            cursor = await db.execute(
                "select user_id, joined_at from members where study_id = ? order by joined_at",
                (study_id,),
            )
            rows = await cursor.fetchall()
        finally:
            await db.close()
        return [
            {
                "user_id": int(row["user_id"]),
                "joined_at": row["joined_at"],
            }
            for row in rows
        ]

    async def is_member(self, study_id, user_id):
        db = await self._connect()
        try:
            cursor = await db.execute(
                "select 1 from members where study_id = ? and user_id = ?",
                (study_id, int(user_id)),
            )
            row = await cursor.fetchone()
        finally:
            await db.close()
        return row is not None

    async def add_member_if_open(self, study_id, user_id):
        async with self._write_lock:
            db = await self._connect()
            try:
                cursor = await db.execute("select * from studies where study_id = ?", (study_id,))
                study = self._study_from_row(await cursor.fetchone())
                if not study:
                    return "missing"
                if study.status != "open":
                    return "closed"

                cursor = await db.execute(
                    "select count(*) as count from members where study_id = ?",
                    (study_id,),
                )
                count = int((await cursor.fetchone())["count"])
                if study.max_members is not None and count >= study.max_members:
                    return "full"

                try:
                    await db.execute(
                        "insert into members (study_id, user_id, joined_at) values (?, ?, ?)",
                        (study_id, int(user_id), now_iso()),
                    )
                    await db.commit()
                    return "joined"
                except sqlite3.IntegrityError:
                    return "already"
            finally:
                await db.close()

    async def remove_member(self, study_id, user_id):
        async with self._write_lock:
            db = await self._connect()
            try:
                cursor = await db.execute(
                    "delete from members where study_id = ? and user_id = ?",
                    (study_id, int(user_id)),
                )
                await db.commit()
                return cursor.rowcount > 0
            finally:
                await db.close()

    async def close_study(self, study_id):
        async with self._write_lock:
            db = await self._connect()
            try:
                await db.execute(
                    """
                    update studies
                    set status = 'closed', closed_at = coalesce(closed_at, ?)
                    where study_id = ? and status = 'open'
                    """,
                    (now_iso(), study_id),
                )
                await db.commit()
            finally:
                await db.close()
        return await self.get_study(study_id)

    async def end_study(self, study_id):
        async with self._write_lock:
            db = await self._connect()
            try:
                await db.execute(
                    """
                    update studies
                    set status = 'ended', ended_at = coalesce(ended_at, ?)
                    where study_id = ?
                    """,
                    (now_iso(), study_id),
                )
                await db.commit()
            finally:
                await db.close()
        return await self.get_study(study_id)
