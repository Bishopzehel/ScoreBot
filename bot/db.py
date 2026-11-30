import json
import asyncpg

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    guild_id BIGINT NOT NULL,
    thread_id BIGINT NOT NULL UNIQUE,
    leaderboard_channel_id BIGINT NOT NULL,
    categories TEXT NOT NULL,
    points_per_unit DOUBLE PRECISION NOT NULL DEFAULT 1,
    minimum_per_category BIGINT NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    leaderboard_message_id BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS submissions (
    id BIGSERIAL PRIMARY KEY,
    event_id BIGINT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    message_id BIGINT NOT NULL UNIQUE,
    user_id BIGINT NOT NULL,
    username TEXT NOT NULL,
    quantities TEXT NOT NULL,
    evidence TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    total_points DOUBLE PRECISION NOT NULL DEFAULT 0,
    eligible BOOLEAN NOT NULL DEFAULT FALSE,
    reviewer_id BIGINT,
    review_note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS submission_audit (
    id BIGSERIAL PRIMARY KEY,
    submission_id BIGINT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    actor_id BIGINT NOT NULL,
    note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS submissions_event_status_idx
    ON submissions(event_id, status);
"""

class Database:
    def __init__(self, url: str):
        self.url = url
        self.pool = None

    async def connect(self):
        self.pool = await asyncpg.create_pool(self.url, min_size=1, max_size=5, ssl="require")
        async with self.pool.acquire() as conn:
            await conn.execute(SCHEMA)

    async def close(self):
        if self.pool:
            await self.pool.close()

    async def create_event(self, *, name, guild_id, thread_id, leaderboard_channel_id,
                           categories, points_per_unit, minimum_per_category):
        async with self.pool.acquire() as conn:
            return await conn.fetchrow(
                """INSERT INTO events
                (name,guild_id,thread_id,leaderboard_channel_id,categories,points_per_unit,minimum_per_category)
                VALUES($1,$2,$3,$4,$5,$6,$7) RETURNING *""",
                name, guild_id, thread_id, leaderboard_channel_id,
                json.dumps(categories), points_per_unit, minimum_per_category
            )

    async def event_for_thread(self, thread_id):
        async with self.pool.acquire() as conn:
            return await conn.fetchrow(
                "SELECT * FROM events WHERE thread_id=$1 AND status='active'", thread_id
            )

    async def event_by_id(self, event_id):
        async with self.pool.acquire() as conn:
            return await conn.fetchrow("SELECT * FROM events WHERE id=$1", event_id)

    async def add_submission(self, *, event_id, message_id, user_id, username, quantities, evidence):
        async with self.pool.acquire() as conn:
            return await conn.fetchrow(
                """INSERT INTO submissions(event_id,message_id,user_id,username,quantities,evidence)
                VALUES($1,$2,$3,$4,$5,$6) ON CONFLICT(message_id) DO NOTHING RETURNING *""",
                event_id, message_id, user_id, username, json.dumps(quantities), json.dumps(evidence)
            )

    async def review_submission(self, submission_id, status, reviewer_id, note,
                                total_points=None, eligible=None):
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    """UPDATE submissions SET status=$2, reviewer_id=$3, review_note=$4,
                    total_points=COALESCE($5,total_points), eligible=COALESCE($6,eligible),
                    reviewed_at=NOW() WHERE id=$1 AND status='pending' RETURNING *""",
                    submission_id, status, reviewer_id, note, total_points, eligible
                )
                if row:
                    await conn.execute(
                        """INSERT INTO submission_audit(submission_id, action, actor_id, note)
                        VALUES($1,$2,$3,$4)""",
                        submission_id, status, reviewer_id, note
                    )
                return row

    async def submission_audit(self, submission_id):
        async with self.pool.acquire() as conn:
            return await conn.fetch(
                """SELECT action, actor_id, note, created_at
                FROM submission_audit WHERE submission_id=$1 ORDER BY created_at ASC""",
                submission_id
            )

    async def leaderboard(self, event_id):
        # Aggregate category quantities across all approved submissions by a player.
        # Eligibility is evaluated on the player's event-wide totals, not per message.
        async with self.pool.acquire() as conn:
            event = await conn.fetchrow("SELECT * FROM events WHERE id=$1", event_id)
            submissions = await conn.fetch(
                """SELECT user_id, username, quantities, total_points
                FROM submissions WHERE event_id=$1 AND status='approved'""",
                event_id
            )

        categories = json.loads(event["categories"])
        players = {}
        for row in submissions:
            player = players.setdefault(row["user_id"], {
                "user_id": row["user_id"],
                "username": row["username"],
                "points": 0.0,
                "quantities": {name: 0 for name in categories},
                "submissions": 0,
            })
            player["points"] += float(row["total_points"])
            player["submissions"] += 1
            for category, amount in json.loads(row["quantities"]).items():
                if category in player["quantities"]:
                    player["quantities"][category] += int(amount)

        minimum = int(event["minimum_per_category"])
        for player in players.values():
            player["eligible"] = (
                all(player["quantities"][name] >= minimum for name in categories)
                and sum(player["quantities"].values()) >= minimum * len(categories)
            ) if minimum > 0 else True

        return sorted(players.values(), key=lambda p: (-p["points"], p["username"].lower()))

    async def submission(self, submission_id):
        async with self.pool.acquire() as conn:
            return await conn.fetchrow(
                "SELECT * FROM submissions WHERE id=$1", submission_id
            )

    async def set_leaderboard_message(self, event_id, message_id):
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE events SET leaderboard_message_id=$2 WHERE id=$1",
                event_id, message_id
            )
