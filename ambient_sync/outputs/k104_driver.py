#!/usr/bin/env python3
"""Safe runtime RGB probe and control for Thunderobot K104 (258a:0049)."""

from __future__ import annotations

import argparse
import fcntl
import glob
import os
import sys

TARGET_HID_ID = "0003:0000258A:00000049"


def hidiocsfeature(length: int) -> int:
    """Return the Linux HIDIOCSFEATURE ioctl number for a given payload length."""
    return (3 << 30) | (length << 16) | (ord("H") << 8) | 0x06


def hidiocgfeature(length: int) -> int:
    """Return the Linux HIDIOCGFEATURE ioctl number for a given payload length."""
    return (3 << 30) | (length << 16) | (ord("H") << 8) | 0x07


def find_device() -> str:
    """Locate the /dev/hidrawN node for 258a:0049 interface 1."""
    for sys_path in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        uevent_path = os.path.join(sys_path, "device", "uevent")
        try:
            with open(uevent_path, "r", encoding="utf-8", errors="replace") as f:
                lines = dict(
                    line.strip().split("=", 1)
                    for line in f
                    if "=" in line
                )
        except OSError:
            continue

        if (
            lines.get("HID_ID") == TARGET_HID_ID
            and lines.get("HID_PHYS", "").endswith("/input1")
        ):
            return os.path.join("/dev", os.path.basename(sys_path))

    raise FileNotFoundError(
        f"No hidraw device found for {TARGET_HID_ID} (input1)."
    )


def get_feature(fd: int, report_id: int, length: int) -> bytes:
    """Read a HID feature report from an open hidraw file descriptor."""
    buf = bytearray(length)
    buf[0] = report_id
    fcntl.ioctl(fd, hidiocgfeature(length), buf, True)
    return bytes(buf)


def set_feature(fd: int, payload: bytes) -> None:
    """Send a HID feature report to an open hidraw file descriptor."""
    buf = bytearray(payload)
    fcntl.ioctl(fd, hidiocsfeature(len(buf)), buf, True)


def scale6(r: int, g: int, b: int) -> tuple[int, int, int]:
    """Scale 8-bit RGB channels (0..255) to 6-bit controller range (0..63)."""
    return round(r * 63 / 255), round(g * 63 / 255), round(b * 63 / 255)


def send_frame(fd: int, colors: list[tuple[int, int, int]]) -> None:
    """Send 126 per-slot 8-bit RGB colors via Report ID 0x08."""
    if len(colors) != 126:
        raise ValueError(f"Expected 126 slot colors, got {len(colors)}.")
    buf = bytearray([0x08, 0x0A, 0x7A, 0x01])
    for r, g, b in colors:
        buf.extend((
            max(0, min(255, int(r))),
            max(0, min(255, int(g))),
            max(0, min(255, int(b))),
        ))
    set_feature(fd, bytes(buf))


def turn_off_k104() -> bool:
    """Synchronously turn off all 126 runtime RGB slots on K104. Returns True on success."""
    try:
        device = find_device()
        fd = os.open(device, os.O_RDWR)
    except OSError:
        return False
    try:
        send_frame(fd, [(0, 0, 0)] * 126)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def parse_hex_color(value: str) -> tuple[int, int, int]:
    """Parse a 6-character RRGGBB hex string into (r, g, b)."""
    cleaned = value.lstrip("#")
    if len(cleaned) != 6:
        raise argparse.ArgumentTypeError(
            f"Invalid color '{value}': expected 6 hex digits (RRGGBB)."
        )
    try:
        r = int(cleaned[0:2], 16)
        g = int(cleaned[2:4], 16)
        b = int(cleaned[4:6], 16)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid hex color '{value}': {exc}"
        ) from exc
    return r, g, b


KEY_MAP: dict[str, int] = {
    # Row 0
    "esc": 0, "f1": 12, "f2": 18, "f3": 24, "f4": 30, "f5": 36, "f6": 42,
    "f7": 48, "f8": 54, "f9": 60, "f10": 66, "f11": 72, "f12": 78,
    "prtsc": 84, "scrlk": 90, "pause": 96,
    # Row 1
    "grave": 1, "1": 7, "2": 13, "3": 19, "4": 25, "5": 31, "6": 37,
    "7": 43, "8": 49, "9": 55, "0": 61, "minus": 67, "equal": 73,
    "backspace": 79, "ins": 85, "home": 91, "pgup": 97,
    "numlock": 103, "num/": 109, "num*": 115, "num-": 121,
    # Row 2
    "tab": 2, "q": 8, "w": 14, "e": 20, "r": 26, "t": 32, "y": 38,
    "u": 44, "i": 50, "o": 56, "p": 62, "lbracket": 68, "rbracket": 74,
    "backslash": 80, "del": 86, "end": 92, "pgdn": 98,
    "num7": 104, "num8": 110, "num9": 116, "num+": 122,
    # Row 3
    "caps": 3, "a": 9, "s": 15, "d": 21, "f": 27, "g": 33, "h": 39,
    "j": 45, "k": 51, "l": 57, "semicolon": 63, "quote": 69, "enter": 81,
    "num4": 105, "num5": 111, "num6": 117,
    # Row 4
    "lshift": 4, "z": 10, "x": 16, "c": 22, "v": 28, "b": 34, "n": 40,
    "m": 46, "comma": 52, "period": 58, "slash": 64, "rshift": 82, "up": 94,
    "num1": 106, "num2": 112, "num3": 118, "numenter": 124,
    # Row 5
    "lctrl": 5, "lwin": 11, "lalt": 17, "space": 35, "ralt": 53, "fn": 59,
    "menu": 65, "rctrl": 71, "left": 89, "down": 95, "right": 101,
    "num0": 107, "num.": 119,
}


def parse_slot_color(value: str) -> tuple[int, tuple[int, int, int]]:
    """Parse INDEX=RRGGBB into (index, (r, g, b)) for 0 <= index <= 125."""
    if "=" not in value:
        raise argparse.ArgumentTypeError(
            f"Invalid slot spec '{value}': expected INDEX=RRGGBB."
        )
    idx_str, color_str = value.split("=", 1)
    try:
        idx = int(idx_str, 10)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid slot index '{idx_str}': {exc}"
        ) from exc
    if not 0 <= idx <= 125:
        raise argparse.ArgumentTypeError(
            f"Slot index {idx} out of range (expected 0..125)."
        )
    return idx, parse_hex_color(color_str)


def parse_key_color(value: str) -> tuple[int, tuple[int, int, int]]:
    """Parse KEY=RRGGBB into (slot_index, (r, g, b)) using KEY_MAP."""
    if "=" not in value:
        raise argparse.ArgumentTypeError(
            f"Invalid key spec '{value}': expected KEY=RRGGBB."
        )
    key_name, color_str = value.split("=", 1)
    idx = KEY_MAP.get(key_name.lower())
    if idx is None:
        raise argparse.ArgumentTypeError(
            f"Unknown key '{key_name}'. Run with --list-keys to see valid names."
        )
    return idx, parse_hex_color(color_str)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Probe and send runtime RGB commands to Thunderobot K104 (258a:0049)."
    )
    parser.add_argument(
        "--device",
        help="Override hidraw device path (default: auto-detect 258a:0049 input1).",
    )
    parser.add_argument(
        "--bg",
        type=parse_hex_color,
        default=(0, 0, 0),
        metavar="RRGGBB",
        help="Background color for unspecified slots when using --slots or --keys (default: 000000).",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--read",
        action="store_true",
        help="Query safe feature reports (0x05 and 0x08) and print hex dumps.",
    )
    group.add_argument(
        "--color",
        type=parse_hex_color,
        metavar="RRGGBB",
        help="Set solid runtime color via Report ID 0x08 (e.g. 00ff00).",
    )
    group.add_argument(
        "--slots",
        nargs="+",
        type=parse_slot_color,
        metavar="INDEX=RRGGBB",
        help="Set specific LED matrix slots (0..125), e.g. 0=ff0000 1=00ff00.",
    )
    group.add_argument(
        "--keys",
        nargs="+",
        type=parse_key_color,
        metavar="KEY=RRGGBB",
        help="Set specific keys by name, e.g. esc=ff0000 w=00ff00.",
    )
    group.add_argument(
        "--list-keys",
        action="store_true",
        help="List all supported key names for --keys and exit.",
    )

    args = parser.parse_args()

    if args.list_keys:
        print("Supported key names:")
        print(" ".join(sorted(KEY_MAP)))
        return 0

    try:
        device = args.device or find_device()
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Using device: {device}")

    try:
        fd = os.open(device, os.O_RDWR)
    except PermissionError:
        print(
            f"Permission denied opening {device}. "
            "Run with sudo or install the udev rule for 258a:0049.",
            file=sys.stderr,
        )
        return 1
    except OSError as exc:
        print(f"Failed to open {device}: {exc}", file=sys.stderr)
        return 1

    try:
        if args.read:
            r5 = get_feature(fd, 0x05, 6)
            print(f"Report 0x05 ({len(r5)} bytes): {r5.hex(' ')}")
            r8 = get_feature(fd, 0x08, 382)
            print(
                f"Report 0x08 ({len(r8)} bytes, first 32): {r8[:32].hex(' ')}"
            )
        elif args.color is not None:
            r, g, b = args.color
            r6, g6, b6 = scale6(r, g, b)
            send_frame(fd, [(r, g, b)] * 126)
            print(
                f"Sent runtime color #{r:02x}{g:02x}{b:02x} "
                f"(6-bit: {r6}, {g6}, {b6}) via Report 0x08."
            )
        elif args.slots is not None or args.keys is not None:
            entries = args.slots if args.slots is not None else args.keys
            kind = "slot" if args.slots is not None else "key"
            frame = [args.bg] * 126
            for idx, color in entries:
                frame[idx] = color
            send_frame(fd, frame)
            print(
                f"Sent {len(entries)} {kind} color(s) "
                f"(bg=#{args.bg[0]:02x}{args.bg[1]:02x}{args.bg[2]:02x}) via Report 0x08."
            )
    except OSError as exc:
        print(f"HID ioctl failed on {device}: {exc}", file=sys.stderr)
        return 1
    finally:
        os.close(fd)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
