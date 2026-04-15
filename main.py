"""
Entry point for the Python WebSocket game server.

Usage:
    python main.py

Starts the server on port 3002.
"""

import asyncio
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

from server import start_server

if __name__ == "__main__":
    asyncio.run(start_server())
