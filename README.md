# Nordic nRF OTA Firmware Update Client

A minimal, cross-platform command-line tool for updating the firmware of nRF5-based devices over BLE.

Tested on macOS with an iRocks K46BR keyboard. 

## Usage:

```
nordic-ota -n "Device Name" firmware_package.zip
```

> [!TIP]
> On some platforms, the device must be paired but not connected for BLE discovery to work. If the OS automatically reconnects to the device, try running the command first, then quickly disconnect the device.
