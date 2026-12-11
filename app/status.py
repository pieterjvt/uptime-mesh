import time

from .config import Config
from .monitor import revision


def monitor_status(database, monitor, nodes):
    measurements = []
    now = time.time()
    for node in nodes:
        measurement = database.latest(
            "measurement", monitor["id"], node, revision(monitor)
        )
        age = max(0, now - measurement["timestamp"]) if measurement else None
        fresh = measurement is not None and age <= Config.MAX_MEASUREMENT_AGE
        measurements.append(
            {
                "node_id": node,
                "age": round(age, 2) if age is not None else None,
                "fresh": fresh,
                "success": measurement["success"] if fresh else None,
                "response_time_ms": (
                    measurement["response_time_ms"] if measurement else None
                ),
                "status_code": measurement["status_code"] if measurement else None,
                "error": measurement["error"] if fresh else None,
                "timestamp": measurement["timestamp"] if measurement else None,
            }
        )

    current = [item["success"] for item in measurements if item["fresh"]]
    required = 1 if len(nodes) == 1 else 2
    if len(current) < required:
        status = "unknown"
    elif all(current):
        status = "up"
    elif any(current):
        status = "partial"
    else:
        status = "down"

    return {
        "id": monitor["id"],
        "name": monitor["name"],
        "group": monitor["group"],
        "status": status,
        "measurements": measurements,
        "missing": len(nodes) - len(current),
    }


def get_status(database, monitors, cluster):
    return {
        "node_id": Config.NODE_ID,
        "generated_at": time.time(),
        "leader": cluster.leader,
        "active": cluster.is_leader,
        "nodes": cluster.node_status(),
        "incidents": [
            {
                key: item[key]
                for key in (
                    "id",
                    "monitor_id",
                    "name",
                    "node_id",
                    "timestamp",
                    "status",
                )
            }
            for item in database.incidents()
        ],
        "monitors": [
            monitor_status(database, monitor, cluster.nodes) for monitor in monitors
        ],
    }
