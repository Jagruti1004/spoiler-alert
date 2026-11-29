"""Database models (game data only) and the async session factory.

Tables
  players       anonymous device: only a SHA-256 of the client's random token, no accounts
  rounds        one round: filters, the answer's TMDB id, the 10 clues (jsonb), state, score,
                the current clue and when it was shown (the server-side timer)
  round_events  every guess / skip / timeout, for scoring replays and /stats

What is NOT here: titles, plots, posters or any other movie metadata. The result screen
fetches title/year/poster live from TMDB by id (DECISIONS_LOG D5/D17).
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

ROUND_STATES = ("prepared", "active", "won", "lost")
EVENT_KINDS = ("wrong", "skip", "timeout", "correct")


class Base(DeclarativeBase):
    pass


def hash_token(token: str) -> str:
    """Store a hash, so a database leak can't be used to impersonate a device."""
    return hashlib.sha256(token.encode()).hexdigest()


class Player(Base):
    __tablename__ = "players"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Round(Base):
    __tablename__ = "rounds"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    player_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    filters: Mapped[dict] = mapped_column(JSONB, nullable=False)
    filters_key: Mapped[str] = mapped_column(String(64), nullable=False)  # canonical "2000s,2010s|both"
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # [{"text": ..., "evidence": ...}] x 10. Evidence = short exact quote (CC BY-SA excerpt).
    clues: Mapped[list] = mapped_column(JSONB, nullable=False)
    wiki_title: Mapped[str] = mapped_column(Text, nullable=False)  # attribution link for this round
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    gen_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(10), nullable=False)
    clue_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # 1-based, current clue
    clue_shown_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    score: Mapped[float] = mapped_column(Numeric(4, 1), nullable=False, default=10)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    events: Mapped[list["RoundEvent"]] = relationship(
        back_populates="round", order_by="RoundEvent.id", lazy="selectin", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(f"state IN {ROUND_STATES}", name="rounds_state_check"),
        CheckConstraint("clue_number BETWEEN 1 AND 10", name="rounds_clue_number_check"),
        # "my recent rounds" (history for no-repeat) and "my prepared round for these filters"
        Index("ix_rounds_player_created", "player_id", text("created_at DESC")),
        Index("ix_rounds_player_prepared", "player_id", "filters_key", postgresql_where=text("state = 'prepared'")),
        # /stats scans finished rounds only
        Index("ix_rounds_ended", "ended_at", postgresql_where=text("ended_at IS NOT NULL")),
    )


class RoundEvent(Base):
    __tablename__ = "round_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    round_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rounds.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    clue_number: Mapped[int] = mapped_column(Integer, nullable=False)
    guessed_tmdb_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    round: Mapped[Round] = relationship(back_populates="events")

    __table_args__ = (CheckConstraint(f"kind IN {EVENT_KINDS}", name="round_events_kind_check"),)


def make_engine(url: str) -> AsyncEngine:
    # Neon closes idle connections and scales to zero; pre_ping avoids "connection closed"
    # errors on the first request after a pause.
    return create_async_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
