"""Compile a trusted TOML inventory into a Docker Compose override."""

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

NAME = re.compile(r"[a-z][a-z0-9-]{0,38}")
PROTECTED = {"demo", "listener", "bootstrap", "grafana", "loki", "alloy",
             "prometheus", "alertmanager"}
LIMIT = 12


def validate(registry):
    if not isinstance(registry, dict) or len(registry) > LIMIT:
        raise ValueError(f"Use up to {LIMIT} service entries")
    for name, mode in registry.items():
        if not NAME.fullmatch(name) or name in PROTECTED:
            raise ValueError(f"Reserved or invalid service name: {name}")
        if mode not in ("observe", "manual", "active"):
            raise ValueError(f"Use observe, manual or active for {name}")
    return registry


def compile_overlay(inventory):
    if set(inventory) != {"services"} or not isinstance(inventory["services"], dict):
        raise ValueError("Expected [services.NAME] entries")
    entries = inventory["services"]
    if not entries or not all(isinstance(v, dict) for v in entries.values()):
        raise ValueError("Provide at least one service table")
    registry = validate({name: row.get("mode", "observe") for name, row in entries.items()})
    init, mounts, volumes = [], [], {}
    services = {
        "bootstrap": {"volumes": init},
        "listener": {"volumes": mounts, "environment": {"HEAL_SERVICES": json.dumps(registry)}},
    }
    for name, row in entries.items():
        if set(row) - {"mode", "port", "path", "command"}:
            raise ValueError(f"Unknown setting in {name}")
        port, path, command = row.get("port"), row.get("path", "/healthz"), row.get("command")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError(f"Invalid port in {name}")
        if not isinstance(path, str) or not re.fullmatch(r"/[a-zA-Z0-9/_~.-]{0,127}", path):
            raise ValueError(f"Expected a local health path in {name}")
        if not isinstance(command, list) or not command or any(
            not isinstance(arg, str) or not arg or "\x00" in arg for arg in command
        ):
            raise ValueError(f"Provide an argument list for {name}")
        volume = f"guard-{name}"
        volumes[volume] = {}
        init.append(f"{volume}:/channels/{name}")
        mounts.append(f"{volume}:/channels/{name}:ro")
        entry = ["python3", "-I", "-B", "/opt/selfheal-guard.py",
                 "--port", str(port), "--path", path]
        if registry[name] in ("active", "manual"):
            entry.append("--active")
        services[name] = {
            "init": True, "restart": "unless-stopped",
            "entrypoint": entry + ["--"],
            "command": [arg.replace("$", "$$") for arg in command],
            "depends_on": {"bootstrap": {"condition": "service_completed_successfully"}},
            "volumes": [
                "./selfheal/guard.py:/opt/selfheal-guard.py:ro",
                f"{volume}:/run/selfheal",
            ],
        }
    return {"services": services, "volumes": volumes}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inventory", type=Path)
    cli.add_argument("--output", "-o", type=Path)
    cli.add_argument("--plan", action="store_true", help="preview only, write nothing")
    opts = cli.parse_args()
    try:
        config = tomllib.loads(opts.inventory.read_text(encoding="utf-8"))
        overlay = compile_overlay(config)
        if opts.plan:
            for name, row in config["services"].items():
                mode = row.get("mode", "observe")
                path = row.get("path", "/healthz")
                print(f"{name:39} {mode:8}  127.0.0.1:{row['port']}{path}")
        elif opts.output:
            with opts.output.open("x", encoding="utf-8") as out:
                json.dump(overlay, out, indent=2)
                out.write("\n")
        else:
            print(json.dumps(overlay, indent=2))
    except (ValueError, OSError) as exc:
        sys.exit(f"Inventory error: {exc}")
