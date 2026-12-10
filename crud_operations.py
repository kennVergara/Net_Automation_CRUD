"""crud_operations.py
Connection manager and CRUD functions for the network automation tool.

Part 1: inventory loading, safe connection handling, and Read operations.
(Create, Update and Delete functions get added to this file in the next steps.)
"""

import os
from datetime import datetime

import yaml
from netmiko import ConnectHandler
from netmiko.exceptions import (
    NetmikoAuthenticationException,
    NetmikoTimeoutException,
)


# ---------------------------------------------------------------------------
# Inventory and connection handling
# ---------------------------------------------------------------------------

def load_devices(path="devices.yaml"):
    """Read the device inventory from the YAML file and return a list of dicts."""
    with open(path) as f:
        return yaml.safe_load(f)["devices"]


def connect(device):
    """Open an SSH session to one device.

    Returns a Netmiko connection, or None if the connection failed.
    Errors are caught and printed so the script never crashes.
    """
    # 'name' is only our own label; Netmiko does not accept it as a parameter.
    params = {key: value for key, value in device.items() if key != "name"}
    try:
        return ConnectHandler(**params)
    except NetmikoTimeoutException:
        print(f"[{device['name']}] Connection timed out. Is the device up and reachable?")
    except NetmikoAuthenticationException:
        print(f"[{device['name']}] Authentication failed. Check the username/password in devices.yaml.")
    except Exception as error:
        print(f"[{device['name']}] Unexpected error: {error}")
    return None


def run_on_devices(devices, action):
    """Run one action function against each selected device, one at a time."""
    for device in devices:
        action(device)


# ---------------------------------------------------------------------------
# READ operations (use send_command)
# ---------------------------------------------------------------------------

def show_interfaces(device):
    """Read: show ip interface brief."""
    conn = connect(device)
    if conn is None:
        return
    with conn:
        print(f"\n=== {device['name']}: interface status ===")
        print(conn.send_command("show ip interface brief"))


def show_routes(device):
    """Read: show ip route."""
    conn = connect(device)
    if conn is None:
        return
    with conn:
        print(f"\n=== {device['name']}: routing table ===")
        print(conn.send_command("show ip route"))


def backup_config(device):
    """Read: save the running-config to a timestamped .txt file in ./backups."""
    conn = connect(device)
    if conn is None:
        return
    with conn:
        config = conn.send_command("show running-config")

    os.makedirs("backups", exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = os.path.join("backups", f"{device['name']}_{stamp}.txt")
    with open(filename, "w") as f:
        f.write(config)
    print(f"[{device['name']}] Backup saved to {filename}")


# ---------------------------------------------------------------------------
# Shared helper for every change (Create / Update / Delete)
# ---------------------------------------------------------------------------

def apply_and_verify(device, commands, verify_command):
    """Push config commands, save them, then run a show command to confirm.

    - send_config_set() enters config mode, sends the commands, and exits.
    - save_config() runs 'write memory' so the change survives a reload.
    - verify_command is a show command whose output proves the change.
    """
    conn = connect(device)
    if conn is None:
        return
    with conn:
        output = conn.send_config_set(commands)
        # IOS prints '% ...' when it rejects a command, so surface those errors.
        if "% " in output:
            print(f"[{device['name']}] The device rejected a command:\n{output}")
        conn.save_config()
        print(f"[{device['name']}] Change applied and saved. Verification:")
        result = conn.send_command(verify_command).strip()
        print(result if result else "(no matching entry found on the device)")


# ---------------------------------------------------------------------------
# CREATE operations (use send_config_set)
# ---------------------------------------------------------------------------

def create_loopback(device, number, ip, mask):
    """Create: a new Loopback interface with an IP address."""
    commands = [
        f"interface Loopback{number}",
        f"ip address {ip} {mask}",
        "no shutdown",
    ]
    apply_and_verify(
        device, commands, f"show ip interface brief | include Loopback{number}"
    )


def create_static_route(device, network, mask, next_hop):
    """Create: a new static route."""
    commands = [f"ip route {network} {mask} {next_hop}"]
    apply_and_verify(device, commands, "show ip route static")


def create_user(device, username, password):
    """Create: a new local administrative user (privilege 15)."""
    commands = [f"username {username} privilege 15 secret {password}"]
    apply_and_verify(
        device, commands, f"show running-config | include username {username}"
    )


# ---------------------------------------------------------------------------
# Safety guards
# ---------------------------------------------------------------------------

# Our SSH session runs over this interface, so changing it would cut us off.
MANAGEMENT_INTERFACES = {"gigabitethernet0/0", "gi0/0", "g0/0"}


def is_management_interface(interface):
    """True if the interface name refers to the management interface."""
    return interface.replace(" ", "").lower() in MANAGEMENT_INTERFACES


# ---------------------------------------------------------------------------
# UPDATE operations (use send_config_set)
# ---------------------------------------------------------------------------

def update_description(device, interface, description):
    """Update: change an interface description."""
    commands = [f"interface {interface}", f"description {description}"]
    apply_and_verify(device, commands, f"show interfaces {interface} | include Description")


def update_interface_ip(device, interface, ip, mask):
    """Update: change an interface IP address and subnet mask."""
    if is_management_interface(interface):
        print(f"[{device['name']}] Refused: {interface} is the management link. "
              "Changing its IP would disconnect this script.")
        return
    commands = [f"interface {interface}", f"ip address {ip} {mask}"]
    apply_and_verify(device, commands, f"show ip interface brief | include {interface}")


def set_interface_state(device, interface, enable):
    """Update: 'no shutdown' (enable=True) or 'shutdown' (enable=False)."""
    if not enable and is_management_interface(interface):
        print(f"[{device['name']}] Refused: shutting down {interface} would "
              "disconnect this script.")
        return
    commands = [f"interface {interface}", "no shutdown" if enable else "shutdown"]
    apply_and_verify(device, commands, f"show ip interface brief | include {interface}")


# ---------------------------------------------------------------------------
# DELETE operations (use send_config_set)
# ---------------------------------------------------------------------------

def delete_loopback(device, number):
    """Delete: remove a Loopback interface."""
    commands = [f"no interface Loopback{number}"]
    apply_and_verify(
        device, commands, f"show ip interface brief | include Loopback{number}"
    )


def delete_static_route(device, network, mask, next_hop):
    """Delete: remove one specific static route."""
    commands = [f"no ip route {network} {mask} {next_hop}"]
    apply_and_verify(device, commands, "show ip route static")


def delete_user(device, username):
    """Delete: remove a local user account."""
    if username == device["username"]:
        print(f"[{device['name']}] Refused: '{username}' is the account this "
              "script logs in with.")
        return
    commands = [f"no username {username}"]
    apply_and_verify(
        device, commands, f"show running-config | include username {username}"
    )