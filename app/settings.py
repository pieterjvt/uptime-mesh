import logging
import time

from .config import Config, parse_monitors, parse_notifications

logger = logging.getLogger("uvicorn.mesh")


class Settings:
    def __init__(self, database):
        self.database = database
        self.sections = {
            "monitors": ([], Config.MONITORS, parse_monitors),
            "notifications": ([], Config.NOTIFICATIONS, parse_notifications),
        }
        for name, (_, environment, _) in self.sections.items():
            if environment is not None and database.get("config:" + name) is None:
                database.set(
                    "config:" + name,
                    {
                        "version": [1, Config.NODE_ID],
                        "value": environment,
                    },
                )

    def snapshot(self, name):
        default, _, _ = self.sections[name]
        return self.database.get(
            "config:" + name, {"version": [0, ""], "value": default}
        )

    def get(self, name):
        _, environment, _ = self.sections[name]
        return environment if environment is not None else self.snapshot(name)["value"]

    def locked(self, name):
        return self.sections[name][1] is not None

    def update(self, name, value):
        if self.locked(name):
            raise ValueError("This setting is managed by environment variables")
        _, _, parse = self.sections[name]
        version = max(time.time_ns(), self.snapshot(name)["version"][0] + 1)
        self.database.set(
            "config:" + name,
            {
                "version": [version, Config.NODE_ID],
                "value": parse(value),
            },
        )

    def export(self):
        if not Config.SYNC_CONFIG:
            return {}
        return {name: self.snapshot(name) for name in self.sections}

    def merge(self, snapshots):
        if not Config.SYNC_CONFIG:
            return

        for name, incoming in snapshots.items():
            if name not in self.sections:
                continue
            if incoming["version"] <= self.snapshot(name)["version"]:
                continue

            _, _, parse = self.sections[name]

            try:
                value = parse(incoming["value"])
            except ValueError:
                logger.warning(
                    "Invalid configuration: section=%s source=%s",
                    name,
                    incoming["version"][1],
                )
                continue

            self.database.set(
                "config:" + name,
                {
                    "version": incoming["version"],
                    "value": value,
                },
            )