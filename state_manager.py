"""
In-memory session store keyed by WebSocket connection object.

History uses a collections.deque with maxlen=1000 for O(1) appends and
automatic eviction of the oldest entry when full.
"""

from __future__ import annotations

import uuid

import websockets

from game_types import GameRound, GameState, GameStats


class GameStateManager:
    def __init__(self) -> None:
        self._sessions: dict[websockets.ServerConnection, GameState] = {}

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def create_session(self, ws: websockets.ServerConnection) -> GameState:
        session_id = str(uuid.uuid4())
        state = GameState(session_id=session_id, current_balance=0)
        self._sessions[ws] = state
        return state

    def get_session(self, ws: websockets.ServerConnection) -> GameState | None:
        return self._sessions.get(ws)

    def delete_session(self, ws: websockets.ServerConnection) -> None:
        self._sessions.pop(ws, None)

    # ------------------------------------------------------------------
    # State mutations
    # ------------------------------------------------------------------

    def reset_session(
        self, ws: websockets.ServerConnection, initial_balance: int
    ) -> GameState:
        """Replace the session's state, keeping the same session_id."""
        existing = self._sessions.get(ws)
        session_id = existing.session_id if existing else str(uuid.uuid4())
        state = GameState(session_id=session_id, current_balance=initial_balance)
        self._sessions[ws] = state
        return state

    def record_round(
        self,
        ws: websockets.ServerConnection,
        round_data: GameRound,
        balance_after: int,
    ) -> None:
        """Append a completed round and update stats incrementally."""
        state = self._sessions.get(ws)
        if state is None:
            return

        state.current_balance = balance_after
        state.total_rounds += 1
        state.history.append(round_data)
        self._update_stats(state.stats, round_data)

    # ------------------------------------------------------------------
    # Read helpers
    # ------------------------------------------------------------------

    def get_stats_dict(self, ws: websockets.ServerConnection) -> dict:
        state = self._sessions.get(ws)
        if state is None:
            return GameStats().to_dict()
        return state.stats.to_dict()

    def session_count(self) -> int:
        return len(self._sessions)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _update_stats(stats: GameStats, round_data: GameRound) -> None:
        stats.total_rounds += 1
        if round_data.is_win:
            stats.wins += 1
        else:
            stats.losses += 1

        stats.total_wagered += round_data.bet_amount
        stats.total_payout += round_data.payout
        stats.net_pnl = stats.total_payout - stats.total_wagered
        stats.win_rate = (
            stats.wins / stats.total_rounds if stats.total_rounds > 0 else 0.0
        )
