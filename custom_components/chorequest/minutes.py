"""Add the minutes from a given ChoreQuest reward to that person's input_number timer."""
from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import CONF_POOLS, DOMAIN
from .coordinator import ChoreQuestCoordinator

_LOGGER = logging.getLogger(__name__)


class RewardMinutes:
    """Applies each given reward once, remembering which ones are done."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, coordinator: ChoreQuestCoordinator) -> None:
        self._hass = hass
        self._entry = entry
        self._coordinator = coordinator
        self._store: Store[dict] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.minutes")
        self._done: set[str] = set()
        self._lock = asyncio.Lock()

    async def async_load(self) -> None:
        self._done = set((await self._store.async_load() or {}).get("done", []))

    async def async_apply(self) -> None:
        async with self._lock:
            if not self._coordinator.last_update_success:
                return
            given = (self._coordinator.data or {}).get("given", [])
            pools = self._entry.options.get(CONF_POOLS, {})
            done = set(self._done)
            for item in given:
                if item["id"] in done:
                    continue
                entity_id = pools.get(item["uid"])
                if entity_id:
                    state = self._hass.states.get(entity_id)
                    try:
                        current = float(state.state)
                    except (AttributeError, ValueError):
                        _LOGGER.warning("%s is not available, will try again", entity_id)
                        continue
                    value = current + item["minutes"]
                    top = state.attributes.get("max")
                    if top is not None and value > top:
                        _LOGGER.warning("%s is capped at %s minutes", entity_id, top)
                        value = top
                    await self._hass.services.async_call(
                        "input_number", "set_value", {"entity_id": entity_id, "value": value}, blocking=True
                    )
                    _LOGGER.info("Added %s minutes to %s for %s", item["minutes"], entity_id, item["title"])
                done.add(item["id"])
                # save after each one so a restart never adds the same minutes twice
                await self._store.async_save({"done": sorted(done)})
                self._done = set(done)
            # ids the site no longer sends are too old to come back
            self._done &= {item["id"] for item in given}
