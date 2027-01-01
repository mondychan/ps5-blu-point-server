"""Read Linux interface properties without opening network connections."""

import socket
import time

import psutil


def interfaces():
    addresses = psutil.net_if_addrs()
    result = []
    for name, stat in psutil.net_if_stats().items():

        def values(family, name=name):
            return sorted(
                a.address for a in addresses.get(name, []) if a.family == family
            )

        ipv4, ipv6 = values(socket.AF_INET), values(socket.AF_INET6)
        result.append(
            {
                "name": name,
                "up": stat.isup,
                "mtu": stat.mtu,
                "mac": next(iter(values(psutil.AF_LINK)), None),
                "ipv4": ipv4,
                "ipv6": ipv6,
                "addresses": ipv4 + ipv6,
            }
        )
    return result


def snapshot(selected, baseline, previous):
    networks = interfaces()
    current = next((n for n in networks if n["name"] == selected), None)
    warnings = []
    if selected and not current:
        warnings.append(f"{selected} is missing")
    elif current and not current["up"]:
        warnings.append(f"{selected} is down")
    if baseline and current and current != baseline:
        warnings.append("Interface properties changed since settings were saved")
    if previous and previous != selected:
        warnings.append(f"Previous selection was {previous}")
    return {
        "networks": networks,
        "selected": selected,
        "updated": int(time.time()),
        "warnings": warnings,
    }
