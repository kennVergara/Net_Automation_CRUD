"""app.py
Flask API + web UI for the network automation tool.
Run with:  python app.py   then open http://127.0.0.1:5000
It reuses the same functions as the CLI (crud_operations.py).
"""

import io
import ipaddress
import re
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout

from flask import Flask, jsonify, render_template, request

import crud_operations as ops

app = Flask(__name__)
lock = threading.Lock()  # one SSH job at a time (output capture is shared)


def is_ip(v):
    try:
        ipaddress.IPv4Address(v)
        return True
    except ValueError:
        return False


# Every value from the browser is checked here before it can reach a device.
RULES = {
    "ip": is_ip,
    "number": lambda v: re.fullmatch(r"\d{1,4}", v) is not None,
    "interface": lambda v: re.fullmatch(r"[A-Za-z]+ ?\d+(/\d+)*", v) is not None,
    "username": lambda v: re.fullmatch(r"[A-Za-z0-9_-]{1,32}", v) is not None,
    "password": lambda v: re.fullmatch(r"\S{1,64}", v) is not None,
    "text": lambda v: re.fullmatch(r"[^\r\n]{1,100}", v) is not None,
    "state": lambda v: v in ("up", "down"),
}


def F(name, label, kind, default="", per_device=False):
    return dict(name=name, label=label, kind=kind, default=default, per_device=per_device)


IFACE = F("interface", "Interface", "interface", "Loopback10")
ACTIONS = {
    "create_loopback": dict(group="create", label="New Loopback interface", fn=ops.create_loopback,
        fields=[F("number", "Loopback number", "number", "10"), F("ip", "IP address", "ip", "", True),
                F("mask", "Subnet mask", "ip", "255.255.255.255")]),
    "create_static_route": dict(group="create", label="New static route", fn=ops.create_static_route,
        fields=[F("network", "Destination network", "ip"), F("mask", "Subnet mask", "ip"),
                F("next_hop", "Next-hop IP", "ip")]),
    "create_user": dict(group="create", label="New local admin user", fn=ops.create_user,
        fields=[F("username", "Username", "username"), F("password", "Password", "password")]),
    "show_interfaces": dict(group="read", label="Interface status", fn=ops.show_interfaces, fields=[]),
    "show_routes": dict(group="read", label="Routing table", fn=ops.show_routes, fields=[]),
    "backup_config": dict(group="read", label="Back up running-config", fn=ops.backup_config, fields=[]),
    "update_description": dict(group="update", label="Change interface description", fn=ops.update_description,
        fields=[IFACE, F("description", "New description", "text")]),
    "update_interface_ip": dict(group="update", label="Change interface IP address", fn=ops.update_interface_ip,
        fields=[IFACE, F("ip", "New IP address", "ip", "", True), F("mask", "New subnet mask", "ip")]),
    "set_interface_state": dict(group="update", label="Shut down or enable an interface", fn=ops.set_interface_state,
        fields=[IFACE, F("state", "State", "state", "down")]),
    "delete_loopback": dict(group="delete", label="Remove a Loopback interface", fn=ops.delete_loopback,
        fields=[F("number", "Loopback number", "number", "10")]),
    "delete_static_route": dict(group="delete", label="Remove a static route", fn=ops.delete_static_route,
        fields=[F("network", "Destination network", "ip"), F("mask", "Subnet mask", "ip"),
                F("next_hop", "Next-hop IP", "ip")]),
    "delete_user": dict(group="delete", label="Remove a local user", fn=ops.delete_user,
        fields=[F("username", "Username", "username")]),
}


# The exact commands each action sends, shown in the UI as a preview.
CLI = {
    "create_loopback": ["interface Loopback{number}", "ip address {ip} {mask}", "no shutdown"],
    "create_static_route": ["ip route {network} {mask} {next_hop}"],
    "create_user": ["username {username} privilege 15 secret {password}"],
    "show_interfaces": ["show ip interface brief"],
    "show_routes": ["show ip route"],
    "backup_config": ["show running-config   (saved to the backups folder)"],
    "update_description": ["interface {interface}", "description {description}"],
    "update_interface_ip": ["interface {interface}", "ip address {ip} {mask}"],
    "set_interface_state": ["interface {interface}", "shutdown   (or no shutdown)"],
    "delete_loopback": ["no interface Loopback{number}"],
    "delete_static_route": ["no ip route {network} {mask} {next_hop}"],
    "delete_user": ["no username {username}"],
}


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/meta")
def meta():
    """Devices (never including passwords) and the form definition for each action."""
    devices = [{"name": d["name"], "host": d["host"]} for d in ops.load_devices()]
    actions = {k: {**{x: v[x] for x in ("group", "label", "fields")}, "cli": CLI[k]} for k, v in ACTIONS.items()}
    return jsonify(devices=devices, actions=actions)


def port_open(host):
    """True if the device accepts a TCP connection on the SSH port (22)."""
    try:
        socket.create_connection((host, 22), timeout=1.5).close()
        return True
    except OSError:
        return False


@app.get("/api/status")
def status():
    """Quick reachability check so the UI can show which devices are online."""
    devices = ops.load_devices()
    with ThreadPoolExecutor() as pool:
        online = list(pool.map(lambda d: port_open(d["host"]), devices))
    return jsonify({d["name"]: ok for d, ok in zip(devices, online)})


@app.post("/api/run")
def run():
    body = request.get_json(silent=True) or {}
    spec = ACTIONS.get(body.get("action"))
    if spec is None:
        return jsonify(error="Unknown action."), 400
    if spec["group"] == "delete" and body.get("confirmed") is not True:
        return jsonify(error="Delete actions need confirmation."), 400

    inventory = {d["name"]: d for d in ops.load_devices()}
    names = body.get("devices") or []
    if not names or any(n not in inventory for n in names):
        return jsonify(error="Choose at least one device from the list."), 400

    params, per_device = body.get("params") or {}, body.get("per_device") or {}
    results = []
    for name in names:
        raw = {**params, **(per_device.get(name) or {})}
        try:
            kwargs = {}
            for f in spec["fields"]:
                value = str(raw.get(f["name"], "")).strip()
                if not RULES[f["kind"]](value):
                    raise ValueError(f"Invalid value for '{f['label']}'" +
                                     (f" on {name}." if f["per_device"] else "."))
                kwargs[f["name"]] = value
        except ValueError as error:
            return jsonify(error=str(error)), 400
        if "state" in kwargs:
            kwargs["enable"] = kwargs.pop("state") == "up"

        buffer = io.StringIO()
        with lock, redirect_stdout(buffer):
            try:
                spec["fn"](inventory[name], **kwargs)
            except Exception as error:  # keep the web server alive no matter what
                print(f"[{name}] Error: {error}")
        results.append({"device": name, "output": buffer.getvalue().strip() or "(no output)"})
    return jsonify(results=results)


if __name__ == "__main__":
    # 127.0.0.1 = only this PC can open the page (it can change device configs).
    app.run(host="127.0.0.1", port=5000, debug=False)