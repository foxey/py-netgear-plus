# Python Library for NETGEAR Plus Switches

## What it does

Grabs statistical network data from [supported NETGEAR Switches](#supported-and-tested-netgear-modelsproducts-and-firmwares) from the
[Plus Managed Network Switch](https://www.netgear.com/business/wired/switches/plus/) line. These switches can only be managed using a
Web interface and not through SNMP or cli. This library uses web scraping to collect the switch configuration, statistics and
some basic configuration updates.

## How it works

1. Detecting Switch Model/Product in login.cgi
2. Connects to the Switch and asks for a cookie (`http://IP_OF_SWITCH/login.cgi`)
3. HTTP-Request send to the Switch twice (`http://IP_OF_SWITCH/portStatistics.cgi`) and compared with previous data ("in response time")

### List of port statistics

| Name                          | key from `get_switch_infos()`      | Unit                                |
| ----------------------------- | ---------------------------------- | ----------------------------------- |
| Port {port} Traffic Received  | `port_{port}_traffic_rx_mbytes`    | MB (in response time)               |
| Port {port} Traffic Sent      | `port_{port}_traffic_tx_mbytes`    | MB (in response time)               |
| Port {port} Receiving         | `port_{port}_speed_rx_mbytes`      | MB/s                                |
| Port {port} Transferring      | `port_{port}_speed_tx_mbytes`      | MB/s                                |
| Port {port} IO                | `port_{port}_speed_io_mbytes`      | MB/s                                |
| Port {port} Total Received    | `port_{port}_sum_rx_mbytes`        | MB (since last switch reboot/reset) |
| Port {port} Total Transferred | `port_{port}_sum_tx_mbytes`        | MB (since last switch reboot/reset) |
| Port {port} Connection Speed  | `port_{port}_connection_speed`     | MB/s                                |
| Port {port} Status            | `port_{port}_status`               | "on"/"off"                          |
| Port {poe_port} POE Power     | `port_{poe_port}_poe_power_active` | "on"/"off"                          |

PoE capable models of the GS30x series (GS305EP/EPP, GS308EP/EPP, GS108EP/EPP) also expose per PoE port:

| Name                            | key from `get_switch_infos()`         | Unit                                                   |
| ------------------------------- | ------------------------------------- | ------------------------------------------------------ |
| Port {poe_port} POE Status      | `port_{poe_port}_poe_status`          | "delivering_power"/"searching"/"disabled"              |
| Port {poe_port} POE Delivering  | `port_{poe_port}_poe_power_delivered` | "on"/"off"                                                   |
| Port {poe_port} POE Class       | `port_{poe_port}_poe_class`           | 0-8 or `None` when no powered device                   |
| Port {poe_port} POE Voltage     | `port_{poe_port}_poe_voltage`         | V                                                      |
| Port {poe_port} POE Current     | `port_{poe_port}_poe_current`         | mA                                                     |
| Port {poe_port} POE Power       | `port_{poe_port}_poe_output_power`    | W                                                      |
| Port {poe_port} POE Temperature | `port_{poe_port}_poe_temperature`     | °C                                                     |
| Port {poe_port} POE Fault       | `port_{poe_port}_poe_fault`           | text, "No Error" when fine                             |

The GS316EP/EPP and MS108EUP expose the same keys except `poe_class`. Values that are missing or malformed on the switch page are `None` instead of 0.

`get_port_infos()` and `get_poe_port_infos()` return the same data regrouped per port number.

### List of aggregated statistics

| Sensor Name             | key from `get_switch_infos()` | Unit                  |
| ----------------------- | ----------------------------- | --------------------- |
| Switch IO               | `sum_port_speed_bps_io`       | MB/s                  |
| Switch Traffic Received | `sum_port_traffic_rx`         | MB (in response time) |
| Switch Traffic Sent     | `sum_port_traffic_tx`         | MB (in response time) |

## Supported and tested NETGEAR Models/Products and firmware versions

| Model     | Ports | Firmware versions                      | Bootloader versions |
| --------- | ----- | -------------------------------------- | ------------------- |
| GS105E    | 5     | ?                                      |                     |
| GS105Ev2  | 5     | V1.6.0.15                              | V1.4.0.5-VB         |
| GS105PE   | 5     | V1.6.0.17                              | V1.6.0.2-VB         |
| GS108E    | 8     | V1.00.11                               | V1.00.03            |
| GS108Ev3  | 8     | V2.00.05, V2.06.10, V2.06.17, V2.06.24 | V2.06.01 - V2.06.03 |
| GS108Ev4  | 8     | V1.0.1.3                               |                     |
| GS108EP   | 8     | ? (same firmware as GS108EPP)          |                     |
| GS108EPP  | 8     | V2.0.0.11                              |                     |
| GS108PEv3 | 8     | V2.06.24                               | V0.00.00            |
| GS110EMX  | 10    | V1.0.2.8                               |                     |
| GS116Ev2  | 16    | V2.6.0.48, V2.6.0.50                   |                     |
| GS305E    | 5     | V1.0.0.16                              | V1.0.0.2            |
| GS305EP   | 5     | V1.0.1.1                               |                     |
| GS305EPP  | 5     | V1.0.1.4                               |                     |
| GS308E    | 8     | V1.00.11                               | V1.00.03            |
| GS308EP   | 8     | V1.0.0.10, V1.0.1.4, V2.0.0.5          |                     |
| GS308EPP  | 8     | V1.0.1.4                               |                     |
| GS308Ev4  | 8     | V1.0.1.3                               |                     |
| GS316EP   | 16    | V1.0.4.4, V2.0.0.5                     |                     |
| GS316EPP  | 16    | V1.0.4.4                               |                     |
| GS810EMX  | 10    | ?                                      |                     |
| GSS108E   | 8     | ?                                      |                     |
| JGS516PE  | 16    | V2.6.0.48                              |                     |
| JGS524Ev2 | 24    | V2.6.0.48                              |                     |
| JGS524PE  | 24    | ?                                      |                     |
| MS108EUP  | 8     | ?                                      |                     |
| MS305E    | 5     | v1.0.0.9                               |                     |
| MS308E    | 8     | v1.0.0.9                               |                     |
| XS512EM   | 12    | V1.0.2.8                               |                     |
| XS716E    | 16    | ?                                      |                     |

Supported firmware languages: GR (German), EN (English)

### Feature support per model

| Model     | PoE | Port on/off switching | VLAN (802.1Q, read+write) | IP/DHCP config |
| --------- | :-: | :--------------------: | :------------------------: | :--------------: |
| GS105E    |     |                         |                              |                   |
| GS105Ev2  |     | ✓                       |                              |                   |
| GS105PE   |     | ✓                       |                              |                   |
| GS108E    |     |                         |                              |                   |
| GS108Ev3  |     | ✓                       | ✓                            | read-only         |
| GS108Ev4  |     |                         |                              |                   |
| GS108EP   | ✓   |                         |                              |                   |
| GS108EPP  | ✓   |                         |                              |                   |
| GS108PEv3 |     |                         |                              |                   |
| GS110EMX  |     | ✓                       |                              |                   |
| GS116Ev2  |     | ✓                       |                              |                   |
| GS305E    |     | ✓                       |                              |                   |
| GS305EP   | ✓   |                         |                              |                   |
| GS305EPP  | ✓   |                         |                              |                   |
| GS308E    |     |                         |                              |                   |
| GS308EP   | ✓   |                         |                              |                   |
| GS308EPP  | ✓   |                         |                              |                   |
| GS308Ev4  |     |                         |                              |                   |
| GS316EP   | ✓   | ✓                       |                              |                   |
| GS316EPP  | ✓   | ✓                       |                              |                   |
| GS810EMX  |     |                         |                              |                   |
| GSS108E   |     |                         |                              |                   |
| JGS516PE  |     | ✓                       |                              |                   |
| JGS524Ev2 |     | ✓                       | ✓                            | read-only         |
| JGS524PE  |     | ✓                       |                              |                   |
| MS108EUP  | ✓   |                         |                              |                   |
| MS305E    |     |                         |                              |                   |
| MS308E    |     |                         |                              |                   |
| XS512EM   |     |                         |                              |                   |
| XS716E    |     |                         |                              |                   |

"PoE" is PoE power delivery only (`turn_on_poe_port()`/`turn_off_poe_port()`), not
generic data-port switching. On the GS30x PoE models (GS305EP/EPP, GS308EP/EPP,
GS108EP/EPP) it is independent from "Port on/off switching" — those models support
the former but not the latter. GS316EP/EPP support both, independently of each
other, but do not support VLAN or IP config on this library.

## Unsupported models

There are currently no known-unsupported models tracked here; if your switch
isn't listed above, see `HOWTO_Add_New_Models.md` for how to add it.

## CLI usage

```shell
export NETGEAR_PLUS_PASSWORD=s3cr3t # replace with your password
ngp-cli login 192.168.178.68 # replace with IP address of your switch
ngp-cli status
ngp-cli port list        # link status, speed and settings per port
ngp-cli poe status       # PoE config and live status per port (PoE models)
ngp-cli poe off 7        # disable / enable / power-cycle PoE on a port
ngp-cli poe on 7
ngp-cli poe cycle 7
ngp-cli vlan status      # 802.1Q VLANs, port membership and PVIDs (GS30xEP(P), GS108Ev3, JGS524Ev2)
ngp-cli logout
ngp-cli -h
```

## Library Usage

### Create a python virtual environment

```shell
python3 -m venv .venv
source .venv/bin/activate
pip install py-netgear-plus
```

Using this VENV go to your local source folder

### Example calls

```shell
cd src
python3
```

```python
ip = "192.168.178.68"  # replace with IP address of your switch
p = "fyce4gKZemkqjDY"  # replace with your password
import py_netgear_plus

sw = py_netgear_plus.NetgearSwitchConnector(ip, p)
sw.autodetect_model()
sw.get_login_cookie()

data = sw.get_switch_infos()
print(sw.switch_model.MODEL_NAME)
print(data["port_1_sum_rx_mbytes"])
print(data)
sw.turn_off_poe_port(1)  # Supported only on PoE capable models
sw.turn_on_poe_port(1)
sw.turn_off_port(1)  # Supported only on models with port switching
sw.turn_on_port(1)
```

### Port settings

On supported models, selected port settings can be changed while unspecified
settings are preserved:

```python
from py_netgear_plus import PORT_SPEED_DISABLED

sw.set_port_settings(
    8,
    name="Office PC",
    speed=PORT_SPEED_DISABLED,
    flow_control=False,
)
```

`set_port_name(port, name)` remains available as a convenience wrapper around
`set_port_settings()`.

Port-speed constants and their underlying API values are:

| Constant | API value | Setting |
| --- | ---: | --- |
| `PORT_SPEED_AUTO` | `1` | Auto |
| `PORT_SPEED_DISABLED` | `2` | Disabled |
| `PORT_SPEED_10_HALF` | `3` | 10M half duplex |
| `PORT_SPEED_10_FULL` | `4` | 10M full duplex |
| `PORT_SPEED_100_HALF` | `5` | 100M half duplex |
| `PORT_SPEED_100_FULL` | `6` | 100M full duplex |

On GS308EP/EPP and GS108EP/EPP, `turn_on_poe_port()` / `turn_off_poe_port()` only
change whether the port delivers power; its priority, power mode, power limit
and detection settings are kept. If those current settings cannot be read, the
port is left unchanged and `False` is returned.
