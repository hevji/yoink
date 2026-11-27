"""Best-effort detection of an active VPN or Cloudflare WARP."""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

# Adapter and interface names that only VPN software uses. Plain tunnel names
# such as Teredo or WAN Miniport are deliberately absent: Windows always has
# them, so they would flag every machine.
_VPN_HINTS = (
    "wireguard",
    "nordlynx",
    "nordvpn",
    "protonvpn",
    "proton vpn",
    "mullvad",
    "tailscale",
    "zerotier",
    "openvpn",
    "tap-windows",
    "windscribe",
    "surfshark",
    "expressvpn",
    "cyberghost",
    "vpn",
)

_LINUX_TUNNELS = ("tun", "tap", "wg", "ppp")
# macOS keeps utun0-3 around for system services, so only the default route
# tells whether a tunnel is actually carrying traffic.
_MAC_TUNNELS = ("utun", "ppp", "ipsec")

_NETWORK_CLASS = "{4D36E972-E325-11CE-BFC1-08002BE10318}"
_NETWORK_KEY = rf"SYSTEM\CurrentControlSet\Control\Network\{_NETWORK_CLASS}"
_ADAPTER_CLASS_KEY = rf"SYSTEM\CurrentControlSet\Control\Class\{_NETWORK_CLASS}"

_CONNECTED_RE = re.compile(r"\bconnected\b", re.IGNORECASE)
_DEFAULT_INTERFACE_RE = re.compile(r"^\s*interface:\s*(\S+)", re.MULTILINE)


def _vpn_label(name: str) -> str | None:
    lowered = name.lower()
    for hint in _VPN_HINTS:
        if hint in lowered:
            return name.strip()
    return None


def _warp_executable() -> str | None:
    found = shutil.which("warp-cli")
    if found:
        return found
    if os.name == "nt":
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        candidate = Path(program_files) / "Cloudflare" / "Cloudflare WARP" / "warp-cli.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _warp_connected() -> bool:
    executable = _warp_executable()
    if not executable:
        return False
    try:
        result = subprocess.run(
            [executable, "status"],
            capture_output=True,
            text=True,
            timeout=5,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    # "Disconnected" must not count, hence the word-boundary match.
    return bool(_CONNECTED_RE.search(f"{result.stdout}\n{result.stderr}"))


def _windows_adapter_names() -> list[str]:
    import winreg

    names: list[str] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _NETWORK_KEY) as root:
            for index in range(winreg.QueryInfoKey(root)[0]):
                guid = winreg.EnumKey(root, index)
                try:
                    with winreg.OpenKey(root, rf"{guid}\Connection") as connection:
                        name, _ = winreg.QueryValueEx(connection, "Name")
                except OSError:
                    continue
                if isinstance(name, str) and name:
                    names.append(name)
    except OSError:
        pass
    return names


def _windows_adapter_descriptions() -> list[str]:
    import winreg

    descriptions: list[str] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _ADAPTER_CLASS_KEY) as root:
            for index in range(winreg.QueryInfoKey(root)[0]):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, index)) as adapter:
                        description, _ = winreg.QueryValueEx(adapter, "DriverDesc")
                except OSError:
                    continue
                if isinstance(description, str) and description:
                    descriptions.append(description)
    except OSError:
        pass
    return descriptions


def _macos_default_interface() -> str | None:
    try:
        result = subprocess.run(
            ["route", "-n", "get", "default"],
            capture_output=True,
            text=True,
            timeout=3,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = _DEFAULT_INTERFACE_RE.search(result.stdout)
    return match.group(1) if match else None


def _posix_label() -> str | None:
    try:
        names = [name for _, name in socket.if_nameindex()]
    except OSError:
        names = []

    for name in names:
        if "warp" in name.lower():
            return "Cloudflare WARP"
        label = _vpn_label(name)
        if label:
            return label

    if sys.platform == "darwin":
        interface = _macos_default_interface()
        if interface and interface.startswith(_MAC_TUNNELS):
            return f"VPN ({interface})"
    elif sys.platform.startswith("linux"):
        for name in names:
            if name.startswith(_LINUX_TUNNELS):
                return f"VPN ({name})"
    return None


def _windows_label() -> str | None:
    for name in _windows_adapter_names() + _windows_adapter_descriptions():
        label = _vpn_label(name)
        if label:
            return label
    return None


def detect_vpn() -> str | None:
    """Return a short label for an active VPN/WARP, or None when unsure."""
    if _warp_connected():
        return "Cloudflare WARP"
    if os.name == "nt":
        return _windows_label()
    return _posix_label()
