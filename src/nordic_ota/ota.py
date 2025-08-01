import asyncio
from dataclasses import dataclass
import enum
import struct
import zlib

from bleak import BleakClient
import logging

from .package import OTAPackage, FirmwareType

logger = logging.getLogger("nordic-ota")


DFU_SERVICE_UUID = "0000FE59-0000-1000-8000-00805F9B34FB"
DFU_CONTROLPOINT_UUID = "8EC90001-F315-4F60-9FB8-838830DAEA50"
DFU_PACKET_UUID = "8EC90002-F315-4F60-9FB8-838830DAEA50"

SYSTEMID_READ_UUID = "00002A23-0000-1000-8000-00805F9B34FB"
HARDWARE_READ_UUID = "00002A27-0000-1000-8000-00805F9B34FB"
SOFTWARE_READ_UUID = "00002A28-0000-1000-8000-00805F9B34FB"
FIRMWARE_READ_UUID = "00002A26-0000-1000-8000-00805F9B34FB"
MODEL_NUMBER_READ_UUID = "00002A24-0000-1000-8000-00805F9B34FB"
SERIAL_NUMBER_READ_UUID = "00002A25-0000-1000-8000-00805F9B34FB"

class TransferType(enum.IntEnum):
    InitPacket = 1
    Firmware = 2


@dataclass
class DeviceInfo:
    system_id: str | None = None
    hardware: str | None = None
    software: str | None = None
    firmware: str | None = None
    model_number: str | None = None
    serial_number: str | None = None


@dataclass
class ObjectInfo:
    max_size: int
    offset: int
    crc32: int

@dataclass
class ChecksumInfo:
    offset: int
    crc32: int


class NordicUpdater:
    def __init__(self, client: BleakClient, package: OTAPackage):
        self._client = client
        self._package = package
        self._response_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=1)
        if self._package.types != (FirmwareType.Application, ):
            raise NotImplementedError(f"Unsuported firmware types: {self._package.types}")

    async def get_info(self) -> DeviceInfo:
        info = DeviceInfo()
        if self._client.services.get_characteristic(SYSTEMID_READ_UUID) is not None:
            info.system_id = (await self._client.read_gatt_char(SYSTEMID_READ_UUID)).decode()
        if self._client.services.get_characteristic(HARDWARE_READ_UUID) is not None:
            info.hardware = (await self._client.read_gatt_char(HARDWARE_READ_UUID)).decode()
        if self._client.services.get_characteristic(SOFTWARE_READ_UUID) is not None:
            info.software = (await self._client.read_gatt_char(SOFTWARE_READ_UUID)).decode()
        if self._client.services.get_characteristic(FIRMWARE_READ_UUID) is not None:
            info.firmware = (await self._client.read_gatt_char(FIRMWARE_READ_UUID)).decode()
        if self._client.services.get_characteristic(MODEL_NUMBER_READ_UUID) is not None:
            info.model_number = (await self._client.read_gatt_char(MODEL_NUMBER_READ_UUID)).decode()
        if self._client.services.get_characteristic(SERIAL_NUMBER_READ_UUID) is not None:
            info.serial_number = (await self._client.read_gatt_char(SERIAL_NUMBER_READ_UUID)).decode()

        return info

    async def run(self):
        fw = self._package.get_firmware(FirmwareType.Application)
        assert fw is not None

        logger.info(f"Device info: {await self.get_info()}")
        await self._client.start_notify(DFU_CONTROLPOINT_UUID, self._on_notification)

        await self._send_data(TransferType.InitPacket, fw.init_packet)
        await self._send_data(TransferType.Firmware, fw.firmware)

    async def _send_control(self, buf: bytes) -> bytes:
        logger.debug(f"> control command: {buf.hex()}")
        await self._client.write_gatt_char(DFU_CONTROLPOINT_UUID, buf)
        resp = await self._response_queue.get()
        logger.debug(f"< control response: {resp.hex()}")
        if resp[2] != 1:
            raise RuntimeError("Command failed")
        return resp

    async def _read_checksum(self) -> ChecksumInfo:
        response = await self._send_control(b'\x03')
        offset, crc32 = struct.unpack("<LL", response[3:])
        return ChecksumInfo(offset=offset, crc32=crc32)

    async def _set_prn(self, prn: int):
        await self._send_control(struct.pack('<BH', 2, prn))

    async def _select_command(self, type: TransferType) -> ObjectInfo:
        response = await self._send_control(bytes([6, type]))
        max_size, offset, crc32 = struct.unpack("<LLL", response[3:])
        return ObjectInfo(max_size=max_size, offset=offset, crc32=crc32)

    async def _create_command(self, type: TransferType, size: int):
        await self._send_control(struct.pack('<BBL', 1, type, size))

    async def _send_data(self, type: TransferType, data: bytes):
        data_crc32 = zlib.crc32(data)
        object_info = await self._select_command(type)
        if object_info.crc32 == data_crc32:
            logger.info(f"{type} data already sent")
            return

        logger.info(f"Transferring {type.name}")

        object_size = object_info.max_size
        offset = object_info.offset
        await self._set_prn(0)
        await self._create_command(type, min(len(data) - object_info.offset, object_size))
        await asyncio.sleep(0.4)
        for object_start in range((offset // object_size) * object_size, len(data), object_size):
            object_data = data[object_start:object_start + object_size]
            remaining_data = object_data[offset % object_size:]

            await self._transfer_data(remaining_data)
            offset += len(remaining_data)

            checksum_info = await self._read_checksum()
            data_crc32 = zlib.crc32(data[:offset])
            if checksum_info.crc32 != data_crc32:
                raise RuntimeError(f"Checksum validation failed {checksum_info.crc32:08x} != {data_crc32:08x}")
            else:
                logger.debug("Checksum is valid! Sending execute command")
                await self._execute_command()

    async def _execute_command(self):
        await self._send_control(b'\x04')

    async def _transfer_data(self, data: bytes):
        max_payload_size = self._client.mtu_size - 3
        pct = -1
        logger.debug(f"Going to transfer {len(data)} bytes.")
        for offset in range(0, len(data), max_payload_size):
            new_pct = round(100 * offset / len(data))
            if new_pct - pct >= 5 or new_pct == 100:
                pct = new_pct
                logger.info(f"Transferring ({pct}%)...")

            chunk = data[offset:offset + max_payload_size]
            await self._client.write_gatt_char(DFU_PACKET_UUID, chunk, response=False)
            await asyncio.sleep(10e-3)

    async def _on_notification(self, char, data: bytearray):
        while not self._response_queue.empty():
            self._response_queue.get_nowait()

        self._response_queue.put_nowait(data)
