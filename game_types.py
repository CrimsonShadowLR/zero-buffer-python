"""
Core type definitions for the Python game simulator backend.
Mirrors game.types.ts from game-sim-be.

Named game_types.py (not types.py) to avoid shadowing Python's stdlib
types module.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import IntEnum


class MessageType(IntEnum):
    # Client -> Server
    PLAY_ROUND = 1
    GET_HISTORY = 2
    GET_STATS = 3
    RESET_GAME = 4

    # Server -> Client
    ROUND_RESULT = 101
    HISTORY_RESPONSE = 102
    STATS_RESPONSE = 103
    ERROR = 104
    STATE_UPDATE = 105


class ErrorCode(IntEnum):
    INVALID_MESSAGE = 1000
    INVALID_BET_AMOUNT = 1001
    INSUFFICIENT_BALANCE = 1002
    INVALID_RISK_LEVEL = 1003
    INTERNAL_ERROR = 5000


@dataclass(frozen=True)
class RiskConfig:
    multiplier: float
    win_probability: float


RISK_CONFIGS: dict[int, RiskConfig] = {
    0: RiskConfig(multiplier=1.5, win_probability=0.70),  # low
    1: RiskConfig(multiplier=2.0, win_probability=0.50),  # medium
    2: RiskConfig(multiplier=3.0, win_probability=0.33),  # high
    3: RiskConfig(multiplier=5.0, win_probability=0.20),  # max
}

MAX_HISTORY_SIZE = 1000
MAX_BALANCE = 1_000_000_000


@dataclass
class GameRound:
    round_id: int
    timestamp: int
    risk_level: int
    bet_amount: int
    is_win: bool
    multiplier: float
    payout: int
    balance_after: int


@dataclass
class GameStats:
    total_rounds: int = 0
    wins: int = 0
    losses: int = 0
    total_wagered: int = 0
    total_payout: int = 0
    net_pnl: int = 0
    win_rate: float = 0.0

    def to_dict(self) -> dict:
        return {
            "totalRounds": self.total_rounds,
            "wins": self.wins,
            "losses": self.losses,
            "totalWagered": self.total_wagered,
            "totalPayout": self.total_payout,
            "netPnL": self.net_pnl,
            "winRate": self.win_rate,
        }


@dataclass
class GameState:
    session_id: str
    current_balance: int
    total_rounds: int = 0
    history: deque["GameRound"] = field(
        default_factory=lambda: deque(maxlen=MAX_HISTORY_SIZE)
    )
    stats: GameStats = field(default_factory=GameStats)
