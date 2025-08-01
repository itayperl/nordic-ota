from dataclasses import dataclass
from pathlib import Path
from typing import Sequence
import zipfile
from pydantic import BaseModel
from enum import Enum


class FirmwareType(Enum):
    Application = 1
    Bootloader = 2
    SoftDevice = 3
    SoftDeviceBootloader = 4

@dataclass
class FirmwareData:
    init_packet: bytes
    firmware: bytes

class ManifestEntry(BaseModel):
    bin_file: str
    dat_file: str

class ManifestModel(BaseModel):
    application: ManifestEntry
    bootloader: ManifestEntry | None = None
    softdevice: ManifestEntry | None = None
    softdeviceBootloader: ManifestEntry | None = None

class ManifestFile(BaseModel):
    manifest: ManifestModel

class OTAPackage:
    def __init__(self, path: Path):
        self._zf = zipfile.ZipFile(path)
        self._manifest = ManifestFile.model_validate_json(self._zf.read("manifest.json")).manifest

    def _get_entry(self, type: FirmwareType) -> ManifestEntry|None:
        match type:
            case FirmwareType.Application:
                return self._manifest.application
            case FirmwareType.Bootloader:
                return self._manifest.bootloader
            case FirmwareType.SoftDevice:
                return self._manifest.softdevice
            case FirmwareType.SoftDeviceBootloader:
                return self._manifest.softdeviceBootloader

    @property
    def types(self) -> Sequence[FirmwareType]:
        return tuple(t for t in FirmwareType if self._get_entry(t) is not None)

    def get_firmware(self, type: FirmwareType) -> FirmwareData|None:
        entry = self._get_entry(FirmwareType.Application)
        if entry is None:
            return None
        return FirmwareData(init_packet=self._zf.read(entry.dat_file),
                            firmware=self._zf.read(entry.bin_file))
