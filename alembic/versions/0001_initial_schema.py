"""Initial schema: the tables the sqlite3 code created (0008.45).

Frozen on purpose: this revision does not import the application models, so later model changes
cannot rewrite it. Each table is created only if it is missing, so a database created by the old
sqlite3 code (no alembic_version table yet) is adopted in place: `alembic upgrade head` keeps its
rows. On SQLite the column types are exactly the old INTEGER/REAL/TEXT; PostgreSQL and MySQL get
BIGINT for Telegram ids and a length on the text keys (MySQL cannot index unbounded TEXT).

Revision ID: 0001
Revises:
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
_REAL = sa.Float().with_variant(sa.REAL(), "sqlite")
_KEY = sa.String(255).with_variant(sa.Text(), "sqlite")


def _pk(name: str, type_: sa.types.TypeEngine, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, type_, primary_key=True, autoincrement=False, nullable=nullable)


def _create(name: str, columns: list[sa.Column], index: tuple[str, ...] | None = None) -> None:
    if sa.inspect(op.get_bind()).has_table(name):
        return
    op.create_table(name, *columns)
    if index is not None:
        op.create_index(f"ix_{name}", name, list(index), unique=False)


def upgrade() -> None:
    _create("settings", [_pk("k", _KEY), sa.Column("v", _REAL)])
    _create("whitelist", [_pk("uid", _ID)])
    _create(
        "bans",
        [
            sa.Column("uid", _ID),
            sa.Column("uname", sa.Text),
            sa.Column("ts", sa.Integer),
            sa.Column("reason", sa.Text),
        ],
    )
    _create("stats", [_pk("k", _KEY), sa.Column("v", sa.Integer)])
    _create(
        "groups",
        [_pk("chat_id", _ID), sa.Column("title", sa.Text), sa.Column("added_ts", sa.Integer)],
    )
    _create(
        "warns",
        [_pk("chat_id", _ID), _pk("user_id", _ID), sa.Column("count", sa.Integer)],
    )
    _create(
        "events",
        [
            sa.Column("chat_id", _ID),
            sa.Column("user_id", _ID),
            sa.Column("ts", sa.Integer),
            sa.Column("mtype", sa.Text),
            sa.Column("mlen", sa.Integer),
        ],
        index=("chat_id", "ts"),
    )
    _create(
        "daily",
        [
            _pk("chat_id", _ID),
            _pk("day", sa.String(10).with_variant(sa.Text(), "sqlite")),
            _pk("user_id", _ID),
            sa.Column("msgs", sa.Integer),
        ],
    )
    _create(
        "membership",
        [
            sa.Column("chat_id", _ID),
            sa.Column("user_id", _ID),
            sa.Column("ts", sa.Integer),
            sa.Column("action", sa.Text),
        ],
        index=("chat_id", "ts"),
    )
    _create("group_settings", [_pk("chat_id", _ID), _pk("k", _KEY), sa.Column("v", _REAL)])
    _create(
        "scam_messages",
        [
            sa.Column("chat_id", _ID),
            sa.Column("user_id", _ID),
            sa.Column("ts", sa.Integer),
            sa.Column("fp", sa.Text),
        ],
    )


def downgrade() -> None:
    # Drops the data too: a rollback to an empty schema, as for any first revision.
    for name in (
        "scam_messages",
        "group_settings",
        "membership",
        "daily",
        "events",
        "warns",
        "groups",
        "stats",
        "bans",
        "whitelist",
        "settings",
    ):
        op.drop_table(name)
