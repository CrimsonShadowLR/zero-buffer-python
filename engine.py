"""
Stateless game engine with CSPRNG buffer.

Uses a pre-allocated 1024-byte random buffer refilled only when depleted,
avoiding a per-round syscall and keeping hot-path latency minimal.
"""

from __future__ import annotations

import os

from game_types import ErrorCode, RISK_CONFIGS


class GameError(Exception):
    """Raised for recoverable game-logic errors."""

    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


class GameEngine:
    _BUFFER_SIZE: int = 1024

    def __init__(self) -> None:
        self._buffer: bytearray = bytearray(os.urandom(self._BUFFER_SIZE))
        self._offset: int = 0

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def play(self, bet_amount: int, risk_level: int) -> tuple[bool, float, int]:
        """
        Execute one game round.

        Returns (is_win, multiplier, payout).
        Payout is in cents; 0 on loss.
        """
        config = RISK_CONFIGS.get(risk_level)
        if config is None:
            raise GameError("Invalid risk level", ErrorCode.INVALID_RISK_LEVEL)

        is_win = self._determine_outcome(config.win_probability)
        payout = round(bet_amount * config.multiplier) if is_win else 0
        return is_win, config.multiplier, payout

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _determine_outcome(self, win_probability: float) -> bool:
        random_byte = self._next_byte()
        # byte / 255 < win_probability  <=>  byte < win_probability * 255
        return (random_byte / 255.0) < win_probability

    def _next_byte(self) -> int:
        if self._offset >= self._BUFFER_SIZE:
            self._buffer = bytearray(os.urandom(self._BUFFER_SIZE))
            self._offset = 0

        value = self._buffer[self._offset]
        self._offset += 1
        return value
