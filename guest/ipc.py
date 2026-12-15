#!/usr/bin/env python3
"""ADB transport and VM lifecycle helpers for the DroidVM app daemon."""

import json
import os
from pathlib import Path
import shlex
import socket
import struct
import subprocess
import uuid

SERIAL = os.environ.get("DROIDVM_SERIAL") or os.environ.get("ANDROID_SERIAL") or None
APP = "/data/data/cn.classfun.droidvm"
FOLDER = "/data/media/0/DroidVM/iOS"
VM_NAME = "iOS (DroidVM)"
VM_ID = str(uuid.uuid5(uuid.NAMESPACE_DNS, "ios.droidvm"))
MEM_MB = 4096
OUT = Path(__file__).resolve().parents[1] / "out/app"
BOOT = FOLDER + "/boot.img"
MAX_FRAME = 8 << 20


def adb(*args, timeout=60, check=True):
    result = subprocess.run(
        ["adb", "-s", SERIAL, *map(str, args)],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if check and result.returncode:
        # Keep remote commands and discovery credentials out of diagnostics.
        raise subprocess.CalledProcessError(
            result.returncode, ["adb", args[0]], stderr=result.stderr
        )
    return result.stdout


def sh(command, timeout=60, check=True):
    return adb("shell", "su -c " + shlex.quote(command), timeout=timeout, check=check)


def fix_owner(path):
    sh(
        f'chown "$(stat -c %u {APP}):media_rw" {shlex.quote(str(path))} && chmod 660 {shlex.quote(str(path))}'
    )


class Ipc:
    """One authenticated, locally forwarded TCP connection per call."""

    def call(self, command, **fields):
        run = APP + "/run"
        try:
            discovery = sh(
                f"cat {run}/droidvmd-port.txt && echo && cat {run}/droidvmd-token.txt"
            )
            port_text, token = discovery.split()
            port = int(port_text)
            if not 0 < port < 65536 or len(token) != 32:
                raise ValueError("invalid droidvmd port or token")
            local = int(adb("forward", "tcp:0", f"tcp:{port}").strip())
            try:
                with socket.create_connection(("127.0.0.1", local), timeout=30) as sock:
                    require_success("auth", self.exchange(sock, "auth", token=token))
                    return self.exchange(sock, command, **fields)
            finally:
                adb("forward", "--remove", f"tcp:{local}")
        except (OSError, EOFError, ValueError, subprocess.SubprocessError) as error:
            detail = getattr(error, "stderr", None) or str(error)
            raise SystemExit(f"droidvmd IPC {command}: {detail.strip()}") from None

    @staticmethod
    def receive(sock, size):
        data = bytearray()
        while len(data) < size:
            chunk = sock.recv(size - len(data))
            if not chunk:
                raise EOFError("incomplete droidvmd frame")
            data.extend(chunk)
        return data

    @classmethod
    def exchange(cls, sock, command, **fields):
        request_id = str(uuid.uuid4())
        body = json.dumps(
            dict(fields, type="request", request_id=request_id, command=command),
            ensure_ascii=False,
        ).encode()
        if len(body) > MAX_FRAME:
            raise ValueError("droidvmd request is too large")
        sock.sendall(struct.pack("<I", len(body)) + body)
        while True:
            (size,) = struct.unpack("<I", cls.receive(sock, 4))
            if not 0 < size <= MAX_FRAME:
                raise ValueError("invalid droidvmd response length")
            reply = json.loads(cls.receive(sock, size).removesuffix(b"\0"))
            if not isinstance(reply, dict):
                raise ValueError("droidvmd response is not an object")
            if reply.get("type") == "event":
                continue
            if reply.get("type") != "response" or reply.get("request_id") != request_id:
                raise ValueError(
                    f"unexpected droidvmd message type {reply.get('type')!r}"
                )
            return reply


def require_success(command, reply):
    if reply.get("success") is not True:
        raise SystemExit(
            f"droidvmd {command}: {reply.get('error') or reply.get('message') or 'request failed'}"
        )
    return reply


def find_vm(ipc):
    reply = require_success("vm_list", ipc.call("vm_list"))
    return next((vm for vm in reply["data"] if vm["id"] == VM_ID), None)


def vm_config(persistent):
    protection = os.environ.get("DROIDVM_PROTECTED_VM", "pseudo_unprotected")
    if protection not in ("pseudo_unprotected", "protected_without_firmware"):
        raise SystemExit(f"unsupported DROIDVM_PROTECTED_VM: {protection}")
    config = {
        "id": VM_ID,
        "name": VM_NAME,
        "backend": "crosvm",
        "hypervisor": "gunyah",
        "temporary": not persistent,
        "memory_mb": MEM_MB,
        "cpu_count": 1,
        "protected_vm": protection,
        "hugepages": True,
        "boot": {"protocol": "uefi", "uefi": {"firmware": "", "vars_enabled": False}},
        "gpu_backend": "none",
        "disks": [],
        "networks": [],
        "peripherals": [],
        "screens": {
            "gpu-0": {"enabled": False, "exporter": "none"},
            "simplefb": {
                "enabled": True,
                "exporter": "native",
                "width": 1920,
                "height": 1080,
            },
        },
        "extra_options": [
            "--block",
            BOOT + ",lock=false",
            "--dump-device-tree-blob",
            FOLDER + "/generated.dtb",
        ],
    }
    if os.environ.get("DROIDVM_A15_COMPAT") == "1":
        shim = APP + "/usr/lib/libdroidvm-cxa-a15.so"
        config["environment_variables"] = [
            f"LD_PRELOAD={APP}/lib/libsimpledump.so:{APP}/lib/libcompat_a15.so:{shim}",
        ]
    return config


def register(args):
    ipc = Ipc()
    status = require_success("vm_config_status", ipc.call("vm_config_status"))
    row = find_vm(ipc)
    if row and row["state"] != "STOPPED":
        raise SystemExit(f"stop {VM_NAME} first ({row['state']})")
    config = vm_config(True)
    operation = {"op": "replace" if row else "create", "config": config}
    require_success(
        "vm_config_apply",
        ipc.call(
            "vm_config_apply", revision=status["revision"], operations=[operation]
        ),
    )
    print(f"registered {VM_NAME} ({VM_ID})")


def control(args):
    ipc = Ipc()
    row = find_vm(ipc)
    if args.cmd == "status":
        if row:
            print(f"{VM_NAME} ({VM_ID}): {row['state']} (pid {row['pid']})")
        else:
            print(f"{VM_NAME} ({VM_ID}): not registered (droidvmd reachable)")
        return
    if row is None:
        raise SystemExit(f"{VM_NAME} ({VM_ID}) is not registered")
    command = {"start": "vm_start", "stop": "vm_stop"}[args.cmd]
    require_success(command, ipc.call(command, vm_id=VM_ID))
    print(f"{VM_NAME}: {args.cmd} accepted")


def start(args):
    control(args)
