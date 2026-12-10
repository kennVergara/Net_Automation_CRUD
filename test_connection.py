import yaml
from netmiko import ConnectHandler

with open("devices.yaml") as f:
    devices = yaml.safe_load(f)["devices"]

for dev in devices:
    name = dev.pop("name")
    with ConnectHandler(**dev) as conn:
        print(name, "->", conn.find_prompt())