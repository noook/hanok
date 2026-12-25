#!/usr/bin/python
"""Ansible module, run on the Proxmox host: one guest of guests.yaml, created if missing, corrected if different.

Never deletes, never shrinks a disk, never restarts. With --check it only shows what differs."""
import re
import subprocess

from ansible.module_utils.basic import AnsibleModule

GIB = {"M": 1 / 1024, "G": 1, "T": 1024}


def main():
    module = AnsibleModule(
        supports_check_mode=True,
        argument_spec=dict(
            guest=dict(type="dict", required=True),
            source=dict(type="str", required=True),  # cloud image (vm) or template volume (container)
            storage=dict(type="str", default="local-lvm"),
            bridge=dict(type="str", default="vmbr0"),
            gateway=dict(type="str", required=True),
            user=dict(type="str", required=True),
            ssh_keys=dict(type="path", required=True),
        ),
    )
    p, g = module.params, module.params["guest"]
    vm = g["type"] == "vm"
    tool, vmid = ("qm" if vm else "pct"), str(g["id"])
    disk = "scsi0" if vm else "rootfs"
    ip = f"ip={g['address']}/24,gw={p['gateway']}"
    net = f"bridge={p['bridge']},firewall=1"

    def run(*args, check=True):
        r = subprocess.run([str(a) for a in args], capture_output=True, text=True)
        if check and r.returncode:
            module.fail_json(msg=f"{' '.join(map(str, args[:3]))} failed: {r.stderr.strip() or r.stdout.strip()}")
        return r

    want = {
        "cores": g["cores"],
        "memory": g["memory"],
        "cpuunits": g.get("cpu_weight", 100),
        "onboot": 1,
        "startup": f"order={g['start_order']}",
        "protection": int(bool(g.get("protected"))),
        "nameserver": p["gateway"],
        "tags": "hanok",
    }
    if vm:
        # balloon 0: the memory is really there when the guest needs it, and never lent twice.
        want |= {"name": g["name"], "agent": 1, "balloon": 0, "cpu": "host", "ipconfig0": ip, "ciuser": p["user"]}
    else:
        want |= {"hostname": g["name"], "swap": 0}

    current = run(tool, "config", vmid, check=False)
    if current.returncode:
        if module.check_mode:
            module.exit_json(changed=True, diff=dict(before="", after=f"{g['name']}: new {g['type']} {vmid}\n"))
        options = [x for k, v in want.items() if k != "protection" for x in (f"--{k}", v)]
        if vm:
            run("qm", "create", vmid, *options, "--ostype", "l26", "--machine", "q35", "--scsihw", "virtio-scsi-single",
                "--scsi0", f"{p['storage']}:0,import-from={p['source']},discard=on,iothread=1,ssd=1",
                "--ide2", f"{p['storage']}:cloudinit", "--boot", "order=scsi0", "--serial0", "socket", "--vga", "serial0",
                "--net0", f"virtio,{net}", "--sshkeys", p["ssh_keys"])
            run("qm", "disk", "resize", vmid, "scsi0", f"{g['disk']}G")
        else:
            run("pct", "create", vmid, p["source"], *options, "--ostype", "debian", "--unprivileged", 1,
                "--rootfs", f"{p['storage']}:{g['disk']}", "--net0", f"name=eth0,{net},{ip}",
                "--ssh-public-keys", p["ssh_keys"])
        run(tool, "set", vmid, "--protection", want["protection"])
        module.exit_json(changed=True, diff=dict(before="", after=f"{g['name']}: new {g['type']} {vmid}\n"))

    have = dict(line.split(": ", 1) for line in current.stdout.splitlines() if ": " in line)
    before, after, changes = [], [], []

    def differs(label, old, new, *command):
        before.append(f"{label}: {old}\n")
        after.append(f"{label}: {new}\n")
        changes.append(command)

    defaults = {"cpuunits": "100", "protection": "0", "onboot": "0", "swap": "512", "balloon": have.get("memory")}
    for key, value in want.items():
        old = have.get(key, defaults.get(key, ""))
        if old != str(value):
            differs(key, old, value, tool, "set", vmid, f"--{key}", value)

    # The network card keeps its MAC address; only its bridge, address and firewall switch are ours.
    card = have.get("net0", "")
    mac = re.search(r"([0-9A-F]{2}(?::[0-9A-F]{2}){5})", card)
    ours = [f"bridge={p['bridge']}", "firewall=1"] + ([] if vm else ip.split(","))
    if not set(ours) <= set(card.split(",")):
        kind = f"virtio={mac[1]}" if vm else f"name=eth0,hwaddr={mac[1]}"
        differs("net0", card, ",".join([kind, *ours]), tool, "set", vmid, "--net0", ",".join([kind, *ours]))

    size = re.search(r"size=(\d+)([MGT])", have.get(disk, ""))
    gib = int(size[1]) * GIB[size[2]] if size else 0
    if gib > g["disk"]:
        module.fail_json(msg=f"{g['name']}: its disk is {gib:g} GB, guests.yaml says {g['disk']}. A disk cannot shrink.")
    if gib < g["disk"]:
        grow = ("qm", "disk", "resize") if vm else ("pct", "resize")
        differs("disk", f"{gib:g}G", f"{g['disk']}G", *grow, vmid, disk, f"{g['disk']}G")

    if changes and not module.check_mode:
        for command in changes:
            run(*command)
    pending = run(tool, "pending", vmid, check=False).stdout
    restart = sorted(set(re.findall(r"^(?:new|del) (\w+):", pending, re.M)))
    module.exit_json(
        changed=bool(changes),
        restart_needed=restart,
        diff=dict(before="".join(before), after="".join(after), before_header=g["name"], after_header=g["name"]),
    )


if __name__ == "__main__":
    main()
