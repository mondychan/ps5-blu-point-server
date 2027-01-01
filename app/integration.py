"""Local application telemetry. No console integration is connected."""

import time

import psutil


def application_status():
    process = psutil.Process()
    started = process.create_time()
    return {
        "process": "FastAPI manager",
        "pid": process.pid,
        "state": process.status(),
        "started": started,
        "uptime": max(0, int(time.time() - started)),
        "rss": process.memory_info().rss,
        "console_connected": False,
    }
