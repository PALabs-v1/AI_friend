import asyncio
import logging
import time

from ..config import Config
from ..logging_config import setup_logging
from .base import BaseAgent, install_shutdown_signal_handlers

logger = logging.getLogger("system_agent")


class SystemAgent(BaseAgent):
    """
    The System Pulse Orchestrator.
    Emits periodic 'system.tick' events to drive mesh-wide state evolution.
    """

    def __init__(self, tick_interval: int | None = None):
        super().__init__(name="system_agent")
        self.tick_interval = tick_interval or Config.SYSTEM_TICK_INTERVAL
        self.is_active = False
        self.start_time = time.time()

    async def start(self):
        """Standard startup sequence."""
        await self.connect()
        self.is_active = True
        logger.info(
            f"⚡ {self.name} Online | Heartbeat Interval: {self.tick_interval}s"
        )
        self.spawn(self._pulse_loop())

    async def _pulse_loop(self):
        """The core heartbeat loop."""
        while self.is_active:
            try:
                # 1. Prepare Tick Metadata
                now = time.time()
                uptime = now - self.start_time

                tick_data = {
                    "timestamp": now,
                    "uptime": uptime,
                    "interval": self.tick_interval,
                    "source": self.name,
                }

                # 2. Broadcast to Mesh
                await self.publish("system.tick", tick_data)
                logger.debug("[Pulse] system.tick broadcasted | Uptime: %.1fs", uptime)

                # 3. Wait for next heartbeat
                await asyncio.sleep(self.tick_interval)

            except Exception as e:
                logger.error(f"[Pulse] Heartbeat failure: {e}")
                await asyncio.sleep(5)  # Cooldown on failure

    async def stop(self):
        self.is_active = False
        await super().stop()
        logger.info(f"⚡ {self.name} system heartbeat stopped.")


async def main():
    agent = SystemAgent()
    await agent.start()
    shutdown_trigger = asyncio.Event()
    install_shutdown_signal_handlers(shutdown_trigger)
    await shutdown_trigger.wait()
    await agent.stop()


if __name__ == "__main__":
    setup_logging(level=logging.INFO, json_format=Config.LOG_JSON)
    asyncio.run(main())
