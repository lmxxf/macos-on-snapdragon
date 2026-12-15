"""Host-side tests only. No phone, firmware or network access."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import macos_snapdragon as cli
from guest import pipeline as guest


class Safety(unittest.TestCase):
    def test_writes_are_opt_in(self):
        for action in ["install-host", "deploy"]:
            with (
                patch.object(sys, "argv", ["tool", action]),
                patch.object(guest, "Phone", side_effect=AssertionError),
            ):
                cli.main()

    def test_profile(self):
        proof = json.loads((cli.PROFILE / "checks.json").read_text())
        self.assertEqual(set(proof["modules"]), set(cli.NAMES))
        for n in cli.NAMES:
            self.assertEqual(
                cli.sha(cli.PROFILE / (n + ".ko")), proof["modules"][n]["sha256"]
            )
            self.assertGreater(proof["modules"][n]["matching_named_layouts"], 0)
        self.assertEqual(sum(s.startswith("nproc_guard ") for s in proof["kcfi"]), 5)
        self.assertEqual(sum(s.startswith("cfi/nproc.o ") for s in proof["kcfi"]), 3)

    def test_wrong_release(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "release").write_text("6.6.66-different")
            with self.assertRaises(SystemExit):
                cli.check_prebuilt(d)

    def test_dry_doctor(self):
        calls = []

        def receive(cmd, **kwargs):
            calls.append(cmd)
            return b"0" if cmd[-1] == "su -c 'id -u'" else b""

        with patch.object(
            cli, "read", return_value="List of devices attached\nabc\tdevice"
        ):
            phone = cli.Phone(None)
        with patch.object(subprocess, "check_output", side_effect=receive):
            self.assertEqual(phone.text("id -u"), "0")
        self.assertEqual(calls[0][:4], ["adb", "-s", "abc", "exec-out"])

    def test_fdt(self):
        def fake(cmd):
            if cmd[-1] == "/cpus":
                return "\n".join("cpu@" + str(i) for i in range(6))
            if cmd[-1] == "/reserved-memory":
                return "drm2kgsl_host@1000"
            if cmd[-2] == "/intc":
                return "0 3fff0000 0 10000 0 3ff30000 0 c0000"
            return "1 1000 0 20000000"

        with patch.object(guest, "read", side_effect=fake):
            guest.validate_fdt("stub")
        with patch.object(guest, "read", return_value="cpu@0"):
            with self.assertRaises(SystemExit):
                guest.validate_fdt("stub")

    @unittest.skipUnless(
        (guest.MAC / "scripts/product.py").exists(),
        "run build-guest --prepare-only first",
    )
    def test_upstream_template_offline(self):
        spec = importlib.util.spec_from_file_location(
            "product", guest.MAC / "scripts/product.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cfg, env = mod.load_config("k27-oneplus-mmio")
        with (
            patch.dict(
                os.environ,
                MACOS_ROOT_UUID="MOCK",
                MACOS_INSTANCE="snapdragon",
                DROIDVM_A15_COMPAT="1",
                MACOS_OWNER="10001:media_rw",
            ),
            patch.object(subprocess, "run", side_effect=AssertionError),
        ):
            app = mod.product_app(env)
            app.sh = lambda *a, **kw: "10001"
            app.network_id = lambda: "stand-in"
            v = app.template(True)
            self.assertEqual(v["cpu_count"], 6)
            self.assertEqual(v["gpu_udmabuf_limit_mb"], 1024)
            opts = v["extra_options"]
            self.assertEqual(opts.count("--virtio-mmio-block"), 2)
            self.assertIn("drm-host-mb=512", str(opts))
            self.assertIn(cli.SHIM, str(v["environment_variables"]))
            self.assertIn("MacOS-snapdragon", v["boot"]["uefi"]["firmware"])
            self.assertEqual(v["networks"][0]["network_id"], "stand-in")
            self.assertIn("org.droidvm.local-directory", str(guest.aqua()))
