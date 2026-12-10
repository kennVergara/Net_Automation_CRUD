"""main.py
Interactive CLI menu for the network automation tool.
Run with:  python main.py
"""

import ipaddress

import crud_operations as ops


def choose_devices(devices):
    """Ask which device(s) to work on. Returns a list of device dicts."""
    print("\nSelect target device(s):")
    for number, device in enumerate(devices, start=1):
        print(f"  {number}. {device['name']} ({device['host']})")
    print("  A. All devices")

    choice = input("Choice: ").strip().lower()
    if choice == "a":
        return devices
    if choice.isdigit() and 1 <= int(choice) <= len(devices):
        return [devices[int(choice) - 1]]
    print("Invalid choice.")
    return []


def read_menu(devices):
    """Sub-menu for the Read operations."""
    print("\n--- READ ---")
    print("1. Show interface status")
    print("2. Show routing table")
    print("3. Backup running-config to file")
    choice = input("Choice: ").strip()

    actions = {
        "1": ops.show_interfaces,
        "2": ops.show_routes,
        "3": ops.backup_config,
    }
    if choice not in actions:
        print("Invalid choice.")
        return

    targets = choose_devices(devices)
    ops.run_on_devices(targets, actions[choice])


def ask_ip(prompt):
    """Keep asking until the person types a valid IPv4 address."""
    while True:
        value = input(prompt).strip()
        try:
            ipaddress.IPv4Address(value)
            return value
        except ValueError:
            print("That is not a valid IPv4 address. Try again.")


def create_menu(devices):
    """Sub-menu for the Create operations."""
    print("\n--- CREATE ---")
    print("1. New Loopback interface")
    print("2. New static route")
    print("3. New local admin user")
    choice = input("Choice: ").strip()
    if choice not in ("1", "2", "3"):
        print("Invalid choice.")
        return

    targets = choose_devices(devices)
    if not targets:
        return

    if choice == "1":
        number = input("Loopback number (e.g. 10): ").strip()
        for device in targets:
            # Ask per device so each router gets its own unique address.
            ip = ask_ip(f"[{device['name']}] IP address (e.g. 10.10.10.1): ")
            ops.create_loopback(device, number, ip, "255.255.255.255")
    elif choice == "2":
        network = ask_ip("Destination network (e.g. 172.16.0.0): ")
        mask = ask_ip("Subnet mask (e.g. 255.255.0.0): ")
        next_hop = ask_ip("Next-hop IP (e.g. 192.168.56.12): ")
        for device in targets:
            ops.create_static_route(device, network, mask, next_hop)
    else:
        username = input("New username: ").strip()
        password = input("Password for that user: ").strip()
        for device in targets:
            ops.create_user(device, username, password)


def update_menu(devices):
    """Sub-menu for the Update operations."""
    print("\n--- UPDATE ---")
    print("1. Change an interface description")
    print("2. Change an interface IP address")
    print("3. Shutdown / no shutdown an interface")
    choice = input("Choice: ").strip()
    if choice not in ("1", "2", "3"):
        print("Invalid choice.")
        return

    targets = choose_devices(devices)
    if not targets:
        return
    interface = input("Interface name (e.g. Loopback10 or GigabitEthernet0/1): ").strip()

    if choice == "1":
        description = input("New description: ").strip()
        for device in targets:
            ops.update_description(device, interface, description)
    elif choice == "2":
        for device in targets:
            ip = ask_ip(f"[{device['name']}] New IP address: ")
            mask = ask_ip(f"[{device['name']}] New subnet mask: ")
            ops.update_interface_ip(device, interface, ip, mask)
    else:
        state = input("Type 'down' to shutdown or 'up' for no shutdown: ").strip().lower()
        if state not in ("up", "down"):
            print("Invalid choice.")
            return
        for device in targets:
            ops.set_interface_state(device, interface, enable=(state == "up"))


def confirm(message):
    """Ask for an explicit 'yes' before doing anything destructive."""
    return input(f"{message} Type 'yes' to confirm: ").strip().lower() == "yes"


def delete_menu(devices):
    """Sub-menu for the Delete operations (every action asks for confirmation)."""
    print("\n--- DELETE ---")
    print("1. Remove a Loopback interface")
    print("2. Remove a static route")
    print("3. Remove a local user")
    choice = input("Choice: ").strip()
    if choice not in ("1", "2", "3"):
        print("Invalid choice.")
        return

    targets = choose_devices(devices)
    if not targets:
        return
    names = ", ".join(d["name"] for d in targets)

    if choice == "1":
        number = input("Loopback number to remove: ").strip()
        if not confirm(f"Delete Loopback{number} on {names}?"):
            print("Cancelled.")
            return
        for device in targets:
            ops.delete_loopback(device, number)
    elif choice == "2":
        network = ask_ip("Destination network: ")
        mask = ask_ip("Subnet mask: ")
        next_hop = ask_ip("Next-hop IP: ")
        if not confirm(f"Delete route {network} {mask} via {next_hop} on {names}?"):
            print("Cancelled.")
            return
        for device in targets:
            ops.delete_static_route(device, network, mask, next_hop)
    else:
        username = input("Username to remove: ").strip()
        if not confirm(f"Delete user '{username}' on {names}?"):
            print("Cancelled.")
            return
        for device in targets:
            ops.delete_user(device, username)
    print("Done.")


def main():
    devices = ops.load_devices("devices.yaml")

    while True:
        print("\n===== Network Automation Tool =====")
        print("1. Create")
        print("2. Read")
        print("3. Update")
        print("4. Delete")
        print("0. Exit")
        choice = input("Choice: ").strip()

        if choice == "1":
            create_menu(devices)
        elif choice == "2":
            read_menu(devices)
        elif choice == "3":
            update_menu(devices)
        elif choice == "4":
            delete_menu(devices)
        elif choice == "0":
            print("Goodbye.")
            break
        else:
            print("Invalid choice.")


if __name__ == "__main__":
    main()