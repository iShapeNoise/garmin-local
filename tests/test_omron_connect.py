"""
tests/test_omron_connect.py

Standalone BLE test for the Omron RS7 — connect + optional unlock handshake.
Does NOT read/erase data; only validates connect/pair reliability.

Usage:
    python tests/test_omron_connect.py 00:5F:BF:0E:44:3C
    python tests/test_omron_connect.py 00:5F:BF:0E:44:3C --user 2
    python tests/test_omron_connect.py 00:5F:BF:0E:44:3C --handshake --user 2
    python tests/test_omron_connect.py 00:5F:BF:0E:44:3C --handshake --user 2 --retries 3 --timeout 20
"""
import argparse
import asyncio
import logging
import sys

from bleak import BleakClient, BleakScanner

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("omron_test")

PARENT_SERVICE_UUID = "ecbe3980-c9a2-11e1-b1bd-0002a5d5c51b"   # confirmed via bluetoothctl info
UNLOCK_CHAR_UUID     = "4d0bf320-aee8-11e1-a0d9-0002a5d5c51b"  # candidate — adjust if handshake fails
RX0_NOTIFY_UUID      = "4d0bf320-aee8-11e1-a0d9-0002a5d5c51b"  # candidate — adjust if handshake fails

# Omron "pairing key" sequence used by omblepy; the device slot (user 1 or 2)
# changes which 16-byte key block the device expects this written against.
BASE_KEY = bytes.fromhex("deadbeaf12341234deadbeaf12341234")


def _key_for_user(user: int) -> bytes:
    """
    Build the per-user unlock/pairing payload.
    User 1 -> key as-is. User 2 -> key with the user-slot byte set to 0x02
    (mirrors the per-user EEPROM block addressing used by omblepy's
    writeNewUnlockKey()/_writeBlockEeprom() for multi-user Omron devices).
    """
    key = bytearray(BASE_KEY)
    if user == 2:
        key[0] = 0x02  # user-slot marker byte
    return bytes(key)


def _notify_handler(sender, data: bytearray):
    logger.info(f"[NOTIFY] {sender}: {data.hex()}")


async def discover_services(mac: str, timeout: float):
    async with BleakClient(mac, timeout=timeout, dangerous_use_bleak_cache=True) as client:
        print(f"✅ Connected: {client.is_connected}")
        for svc in client.services:
            print(f"[SERVICE] {svc.uuid}")
            for ch in svc.characteristics:
                print(f"    [CHAR] {ch.uuid}  flags={ch.properties}")
        found = any(s.uuid.lower() == PARENT_SERVICE_UUID for s in client.services)
        print("✅ Parent service found" if found else "❌ Parent service NOT found")
        return found


async def handshake(mac: str, user: int, timeout: float, retries: int):
    key = _key_for_user(user)
    print(f"Using user slot {user}, key={key.hex()}")

    for attempt in range(1, retries + 1):
        print(f"\n=== Attempt {attempt}/{retries} (user={user}) ===")
        try:
            async with BleakClient(mac, timeout=timeout, dangerous_use_bleak_cache=True) as client:
                print(f"✅ Connected: {client.is_connected}")

                await client.start_notify(RX0_NOTIFY_UUID, _notify_handler)
                print("[STEP] Subscribed to RX notify")

                await client.write_gatt_char(UNLOCK_CHAR_UUID, b"\x02" + b"\x00" * 16, response=True)
                print("[STEP] Wrote unlock-init (expect 82 00 notify)")
                await asyncio.sleep(1.0)

                await client.write_gatt_char(UNLOCK_CHAR_UUID, b"\x00" + key, response=True)
                print("[STEP] Wrote unlock-key (expect 80 00 notify)")
                await asyncio.sleep(1.0)

                await client.stop_notify(RX0_NOTIFY_UUID)
                print("✅ Handshake sequence sent — check device display for P -> ⎕")
                return True
        except Exception as e:
            print(f"[OMRON] ❌ Exception during connect/discover: {e}")
            await asyncio.sleep(1.0)
    return False


async def scan(mac: str, timeout: float):
    print(f"Scanning for {mac} (timeout={timeout}s)...")
    device = await BleakScanner.find_device_by_address(mac, timeout=timeout)
    if device is None:
        print("❌ Device not found (not advertising / out of range).")
        return False
    print(f"✅ Found: {device.name} ({device.address})")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mac", help="Device MAC address")
    parser.add_argument("--user", "-u", type=int, choices=[1, 2], default=1,
                         help="User slot to test (1 or 2) — some devices only pair under slot 2")
    parser.add_argument("--handshake", action="store_true",
                         help="Run unlock-characteristic write handshake instead of plain discovery")
    parser.add_argument("--scan-first", action="store_true",
                         help="Scan for the MAC before connecting")
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--retries", type=int, default=3)
    args = parser.parse_args()

    if args.scan_first:
        found = asyncio.run(scan(args.mac, args.timeout))
        if not found:
            sys.exit(1)

    if args.handshake:
        ok = asyncio.run(handshake(args.mac, args.user, args.timeout, args.retries))
    else:
        ok = asyncio.run(discover_services(args.mac, args.timeout))

    if not ok:
        print("\n❌ Stop here — fix pairing/connection before attempting to read/erase data.")
        sys.exit(1)
    print("\n✅ Success.")


if __name__ == "__main__":
    main()
