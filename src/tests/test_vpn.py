import subprocess
import unittest
from unittest import mock

from yoink import vpn


class LabelTests(unittest.TestCase):
    def test_normal_adapters_are_ignored(self):
        for name in (
            "WiFi",
            "Ethernet",
            "Teredo Tunneling Pseudo-Interface",
            "WAN Miniport (SSTP)",
            "Microsoft Wi-Fi Direct Virtual Adapter",
        ):
            self.assertIsNone(vpn._vpn_label(name))

    def test_vpn_adapters_are_recognised(self):
        self.assertEqual(vpn._vpn_label("NordLynx"), "NordLynx")
        self.assertEqual(vpn._vpn_label("WireGuard Tunnel"), "WireGuard Tunnel")
        self.assertEqual(vpn._vpn_label("TAP-Windows Adapter V9"), "TAP-Windows Adapter V9")
        self.assertEqual(vpn._vpn_label("ProtonVPN TUN"), "ProtonVPN TUN")


class WarpTests(unittest.TestCase):
    def _connected(self, stdout: str, stderr: str = "") -> bool:
        result = mock.Mock(stdout=stdout, stderr=stderr)
        with mock.patch.object(vpn, "_warp_executable", return_value="warp-cli"), \
                mock.patch.object(vpn.subprocess, "run", return_value=result):
            return vpn._warp_connected()

    def test_connected(self):
        self.assertTrue(self._connected("Status update: Connected\nNetwork: healthy\n"))

    def test_disconnected_is_not_connected(self):
        self.assertFalse(self._connected("Status update: Disconnected\n"))

    def test_missing_cli(self):
        with mock.patch.object(vpn, "_warp_executable", return_value=None):
            self.assertFalse(vpn._warp_connected())

    def test_timeout_is_not_fatal(self):
        with mock.patch.object(vpn, "_warp_executable", return_value="warp-cli"), \
                mock.patch.object(
                    vpn.subprocess,
                    "run",
                    side_effect=subprocess.TimeoutExpired("warp-cli", 5),
                ):
            self.assertFalse(vpn._warp_connected())


class PosixTests(unittest.TestCase):
    def test_linux_tunnel_interface(self):
        with mock.patch.object(vpn.sys, "platform", "linux"), \
                mock.patch.object(
                    vpn.socket,
                    "if_nameindex",
                    return_value=[(1, "lo"), (2, "eth0"), (3, "tun0")],
                ):
            self.assertEqual(vpn._posix_label(), "VPN (tun0)")

    def test_macos_utun_without_default_route_is_ignored(self):
        with mock.patch.object(vpn.sys, "platform", "darwin"), \
                mock.patch.object(
                    vpn.socket,
                    "if_nameindex",
                    return_value=[(1, "en0"), (2, "utun3")],
                ), \
                mock.patch.object(vpn, "_macos_default_interface", return_value="en0"):
            self.assertIsNone(vpn._posix_label())

    def test_macos_default_route_through_tunnel(self):
        with mock.patch.object(vpn.sys, "platform", "darwin"), \
                mock.patch.object(
                    vpn.socket,
                    "if_nameindex",
                    return_value=[(1, "en0"), (2, "utun3")],
                ), \
                mock.patch.object(vpn, "_macos_default_interface", return_value="utun3"):
            self.assertEqual(vpn._posix_label(), "VPN (utun3)")


class DetectTests(unittest.TestCase):
    def test_warp_wins(self):
        with mock.patch.object(vpn, "_warp_connected", return_value=True), \
                mock.patch.object(vpn, "_windows_label") as windows, \
                mock.patch.object(vpn, "_posix_label") as posix:
            self.assertEqual(vpn.detect_vpn(), "Cloudflare WARP")
            windows.assert_not_called()
            posix.assert_not_called()

    def test_windows_adapter_fallback(self):
        with mock.patch.object(vpn, "_warp_connected", return_value=False), \
                mock.patch.object(vpn.os, "name", "nt"), \
                mock.patch.object(vpn, "_windows_label", return_value="NordLynx"):
            self.assertEqual(vpn.detect_vpn(), "NordLynx")

    def test_no_vpn(self):
        with mock.patch.object(vpn, "_warp_connected", return_value=False), \
                mock.patch.object(vpn.os, "name", "posix"), \
                mock.patch.object(vpn, "_posix_label", return_value=None):
            self.assertIsNone(vpn.detect_vpn())


if __name__ == "__main__":
    unittest.main()
