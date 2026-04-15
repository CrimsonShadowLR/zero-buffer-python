"""
WebSocket handler and message routing.

Reads binary frames, decodes MessagePack, dispatches to engine and state
manager, encodes responses, and writes binary frames back.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

import msgpack
import websockets
import websockets.exceptions
from websockets.http11 import Response
from websockets.datastructures import Headers

from engine import GameEngine, GameError
from game_types import ErrorCode, MessageType, GameRound, MAX_BALANCE
from state_manager import GameStateManager

logger = logging.getLogger(__name__)

HOST = "0.0.0.0"
PORT = 3002


async def handle_connection(
    ws: websockets.ServerConnection,
    engine: GameEngine,
    state_manager: GameStateManager,
) -> None:
    """
    Lifecycle handler for one WebSocket connection.

    Creates a session on connect, processes messages in a loop, and
    cleans up the session on disconnect.
    """
    state_manager.create_session(ws)
    logger.info("Client connected — session created")

    try:
        async for message in ws:
            if not isinstance(message, (bytes, bytearray)):
                await _send_error(
                    ws,
                    ErrorCode.INVALID_MESSAGE,
                    "Expected binary frame",
                )
                continue

            await _dispatch(ws, message, engine, state_manager)

    except websockets.exceptions.ConnectionClosed:
        pass
    finally:
        state_manager.delete_session(ws)
        logger.info("Client disconnected — session deleted")


# ------------------------------------------------------------------
# Dispatch
# ------------------------------------------------------------------

async def _dispatch(
    ws: websockets.ServerConnection,
    raw: bytes | bytearray,
    engine: GameEngine,
    state_manager: GameStateManager,
) -> None:
    try:
        payload = msgpack.unpackb(raw, raw=False)
    except Exception:
        await _send_error(ws, ErrorCode.INVALID_MESSAGE, "Malformed MessagePack")
        return

    if not isinstance(payload, dict):
        await _send_error(ws, ErrorCode.INVALID_MESSAGE, "Expected object payload")
        return

    msg_type = payload.get("type")

    try:
        if msg_type == MessageType.PLAY_ROUND:
            await _handle_play_round(ws, payload, engine, state_manager)
        elif msg_type == MessageType.RESET_GAME:
            await _handle_reset_game(ws, payload, state_manager)
        elif msg_type == MessageType.GET_STATS:
            await _handle_get_stats(ws, state_manager)
        elif msg_type == MessageType.GET_HISTORY:
            await _handle_get_history(ws, payload, state_manager)
        else:
            await _send_error(
                ws,
                ErrorCode.INVALID_MESSAGE,
                f"Unknown message type: {msg_type}",
            )
    except GameError as exc:
        await _send_error(ws, exc.code, str(exc))
    except Exception as exc:
        logger.exception("Unhandled error processing message: %s", exc)
        await _send_error(ws, ErrorCode.INTERNAL_ERROR, "Internal server error")


# ------------------------------------------------------------------
# Handlers
# ------------------------------------------------------------------

async def _handle_play_round(
    ws: websockets.ServerConnection,
    payload: dict,
    engine: GameEngine,
    state_manager: GameStateManager,
) -> None:
    session = state_manager.get_session(ws)
    if session is None:
        raise GameError("Session not found", ErrorCode.INTERNAL_ERROR)

    bet_amount = payload.get("betAmount")
    risk_level = payload.get("riskLevel")

    if not isinstance(bet_amount, int) or bet_amount <= 0:
        raise GameError("betAmount must be a positive integer", ErrorCode.INVALID_BET_AMOUNT)

    if risk_level not in (0, 1, 2, 3):
        raise GameError("riskLevel must be 0, 1, 2, or 3", ErrorCode.INVALID_RISK_LEVEL)

    if bet_amount > session.current_balance:
        raise GameError(
            f"Insufficient balance: {bet_amount} > {session.current_balance}",
            ErrorCode.INSUFFICIENT_BALANCE,
        )

    is_win, multiplier, payout = engine.play(bet_amount, risk_level)

    round_id = session.total_rounds + 1
    timestamp = int(time.time() * 1000)
    balance_after = session.current_balance - bet_amount + payout

    round_data = GameRound(
        round_id=round_id,
        timestamp=timestamp,
        risk_level=risk_level,
        bet_amount=bet_amount,
        is_win=is_win,
        multiplier=multiplier,
        payout=payout,
        balance_after=balance_after,
    )

    state_manager.record_round(ws, round_data, balance_after)

    response = {
        "type": int(MessageType.ROUND_RESULT),
        "roundId": round_id,
        "timestamp": timestamp,
        "isWin": is_win,
        "multiplier": multiplier,
        "payout": payout,
        "balanceAfter": balance_after,
        "stats": state_manager.get_stats_dict(ws),
    }
    await _send(ws, response)


async def _handle_reset_game(
    ws: websockets.ServerConnection,
    payload: dict,
    state_manager: GameStateManager,
) -> None:
    initial_balance = payload.get("initialBalance")

    if (
        not isinstance(initial_balance, int)
        or initial_balance <= 0
        or initial_balance > MAX_BALANCE
    ):
        raise GameError("Invalid initialBalance", ErrorCode.INVALID_MESSAGE)

    state = state_manager.reset_session(ws, initial_balance)

    response = {
        "type": int(MessageType.STATE_UPDATE),
        "balance": state.current_balance,
        "roundCount": state.total_rounds,
        "stats": state.stats.to_dict(),
    }
    await _send(ws, response)


async def _handle_get_stats(
    ws: websockets.ServerConnection,
    state_manager: GameStateManager,
) -> None:
    stats_dict = state_manager.get_stats_dict(ws)
    response = {
        "type": int(MessageType.STATS_RESPONSE),
        "stats": stats_dict,
    }
    await _send(ws, response)


async def _handle_get_history(
    ws: websockets.ServerConnection,
    payload: dict,
    state_manager: GameStateManager,
) -> None:
    session = state_manager.get_session(ws)
    if session is None:
        raise GameError("Session not found", ErrorCode.INTERNAL_ERROR)

    limit = payload.get("limit", 50)
    if not isinstance(limit, int) or limit <= 0:
        limit = 50

    # history is a deque; slice from the right for the most recent `limit` entries
    history_list = list(session.history)
    recent = history_list[-limit:] if len(history_list) > limit else history_list

    rounds = [
        {
            "roundId": r.round_id,
            "timestamp": r.timestamp,
            "riskLevel": r.risk_level,
            "betAmount": r.bet_amount,
            "isWin": r.is_win,
            "multiplier": r.multiplier,
            "payout": r.payout,
            "balanceAfter": r.balance_after,
        }
        for r in recent
    ]

    response = {
        "type": int(MessageType.HISTORY_RESPONSE),
        "rounds": rounds,
    }
    await _send(ws, response)


# ------------------------------------------------------------------
# Transport helpers
# ------------------------------------------------------------------

async def _send(ws: websockets.ServerConnection, data: dict) -> None:
    encoded = msgpack.packb(data, use_bin_type=True)
    await ws.send(encoded)


async def _send_error(
    ws: websockets.ServerConnection, code: int, message: str
) -> None:
    response = {
        "type": int(MessageType.ERROR),
        "code": int(code),
        "message": message,
    }
    try:
        await _send(ws, response)
    except websockets.exceptions.ConnectionClosed:
        pass


# ------------------------------------------------------------------
# Server factory
# ------------------------------------------------------------------

def make_handler(
    engine: GameEngine, state_manager: GameStateManager
) -> Any:
    """Return a bound handler coroutine for use with websockets.serve()."""

    async def handler(ws: websockets.ServerConnection) -> None:
        await handle_connection(ws, engine, state_manager)

    return handler


async def _process_request(
    connection: Any, request: Any
) -> Response | None:
    """Return HTTP 200 for health check requests that are not WebSocket upgrades."""
    upgrade = request.headers.get("Upgrade", "").lower()
    if upgrade != "websocket":
        return Response(
            200,
            "OK",
            Headers([("Content-Length", "2"), ("Content-Type", "text/plain")]),
            b"OK",
        )
    return None


async def start_server() -> None:
    port = int(os.environ.get("PORT", PORT))
    engine = GameEngine()
    state_manager = GameStateManager()
    handler = make_handler(engine, state_manager)

    logger.info("Starting WebSocket server on %s:%d", HOST, port)
    async with websockets.serve(
        handler, HOST, port, process_request=_process_request
    ):
        logger.info("Server listening on ws://%s:%d", HOST, port)
        await asyncio.get_running_loop().create_future()  # run forever
