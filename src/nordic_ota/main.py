import argparse
import asyncio
from pathlib import Path
import sys
import logging

from nordic_ota.package import OTAPackage
from .ota import NordicUpdater
from bleak import BleakClient, BleakScanner, CBScannerArgs

async def async_main() -> None:
    logging.basicConfig(level="INFO")
    logging.getLogger("nordic-ota").setLevel("DEBUG")

    p = argparse.ArgumentParser()
    grp = p.add_mutually_exclusive_group(required=True)
    grp.add_argument("-a", "--address", metavar="BDADDR", help="Discover device by BLE address")
    grp.add_argument("-n", "--device-name", metavar="NAME", help="Discover device by name")
    p.add_argument("ota_package", type=Path, help="OTA package (zip file)")
    args = p.parse_args()

    devices = await BleakScanner.discover(cb=CBScannerArgs(use_bdaddr=True))
    if args.device_name is not None:
        devices = [ dev for dev in devices if dev.name == args.device_name ]
    else:
        devices = [ dev for dev in devices if dev.name == args.address ]

    if len(devices) == 0:
        print("Device not found.")
        sys.exit(1)
    device = devices[0]

    async with BleakClient(device, pair=True) as client:
        updater = NordicUpdater(client, OTAPackage(args.ota_package))
        await updater.run()
    

def main():
    asyncio.run(async_main())
