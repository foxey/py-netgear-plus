# Copyright 2026 Michiel Fokke and contributors.
# SPDX-License-Identifier: Apache-2.0.
"""Definitions of auto-detectable Switch models."""

from contextlib import suppress
from enum import Enum
from typing import ClassVar

from py_netgear_plus.utils import get_all_child_classes_list


class VLANMember(str, Enum):
    """
    Port membership state in an 802.1Q VLAN.

    The enum value is the single-character ports_config code (T/U/E).
    Use ``.name.capitalize()`` for a display label ("Tagged"/...).
    """

    TAGGED = "T"
    UNTAGGED = "U"
    EXCLUDED = "E"

    @property
    def web_code(self) -> str:
        """Code used in the switch HTML hidden-mem field."""
        return _MEMBER_WEB_CODE[self]

    @classmethod
    def from_web_code(cls, code: str) -> "VLANMember":
        """Build from switch HTML hidden-mem code (1/2/3)."""
        return _WEB_CODE_TO_MEMBER[code]


_MEMBER_WEB_CODE = {
    VLANMember.TAGGED: "1",
    VLANMember.UNTAGGED: "2",
    VLANMember.EXCLUDED: "3",
}
_WEB_CODE_TO_MEMBER = {v: k for k, v in _MEMBER_WEB_CODE.items()}


class MultipleModelsDetectedError(Exception):
    """Detection of switch model was not unique."""


class SwitchModelNotDetectedError(Exception):
    """None of the models passed the tests."""


class PortNumberOutofRangeError(Exception):
    """Port number out of range."""


class InvalidCryptFunctionError(Exception):
    """No implementation for the defined CRYPT_FUNCTION."""


class UnknownVLANModeError(Exception):
    """VLAN mode is not recognized."""


class InvalidAdvancedVLANActionError(Exception):
    """Action is not recognized or have incorrect parameters."""


class InvalidVLANVoiceCoSError(Exception):
    """Voice CoS is invalid."""


POE_POWER_LIMIT_TYPE_USER = "2"


class AutodetectedSwitchModel:
    """Base class definition for Netgear Plus Switch Models."""

    SUPPORTED = True
    ALLOWED_COOKIE_TYPES: ClassVar = ["SID"]
    MODEL_NAME = ""
    PORTS = 0
    POE_PORTS: ClassVar = []
    POE_MAX_POWER_ALL_PORTS = None
    POE_MAX_POWER_SINGLE_PORT = None
    POE_SCHEDULING = False
    # Opt-in per model: needs parse_poe_port_settings for the model's PoE page
    # (GS30x only) and a PoEPortConfig.cgi fixture to verify it.
    PRESERVE_POE_SETTINGS = False
    API_TYPE: ClassVar = ""
    CHECKS_AND_RESULTS: ClassVar = []

    AUTODETECT_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/login.cgi"},
        {"method": "get", "url": "http://{ip}/login.htm"},
        {"method": "get", "url": "http://{ip}/"},
    ]

    CRYPT_FUNCTION: ClassVar = "merge_hash"
    LOGIN_TEMPLATE: ClassVar = {
        "method": "post",
        "url": "http://{ip}/login.cgi",
        "params": {"password": "_password_hash"},
    }

    SWITCH_INFO_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/switch_info.htm"},
        {"method": "get", "url": "http://{ip}/switch_info.cgi"},
    ]
    SWITCH_LED_TEMPLATES: ClassVar = []
    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/portStatistics.cgi",
            "params": {"hash": "_client_hash"},
        },
        {
            "method": "post",
            "url": "http://{ip}/port_statistics.htm",
            "params": {"hash": "_client_hash"},
        },
    ]
    PORT_STATUS_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/status.htm",
            "params": {"hash": "_client_hash"},
        }
    ]
    SWITCH_PORT_TEMPLATES: ClassVar = []
    SWITCH_PORT_DESCRIPTION_FIELD: ClassVar = "DESCRIPTION"
    SWITCH_PORT_FLOW_CONTROL_FIELD: ClassVar[str | None] = "FLOW_CONTROL"
    SWITCH_PORT_FLOW_CONTROL_VALUES: ClassVar = {True: 1, False: 2}
    POE_PORT_CONFIG_TEMPLATES: ClassVar = []
    SWITCH_POE_PORT_TEMPLATES: ClassVar = []
    CYCLE_POE_PORT_TEMPLATES: ClassVar = []
    POE_PORT_STATUS_TEMPLATES: ClassVar = []
    LOGOUT_TEMPLATES: ClassVar = [{"method": "post", "url": "http://{ip}/logout.cgi"}]
    SWITCH_REBOOT_TEMPLATES: ClassVar = []
    VLAN_STATUS_TEMPLATES: ClassVar = []
    VLAN_MODE_SET_TEMPLATES: ClassVar = []
    VLAN_ADVANCED_SET_TEMPLATES: ClassVar = []
    VLAN_PVID_SET_TEMPLATES: ClassVar = []
    # Models whose VLAN state is spread over several pages (one membership
    # page per VLAN) set these; vlan_status() then assembles the result
    # instead of parsing VLAN_STATUS_TEMPLATES alone. VLAN_STATUS_TEMPLATES
    # must then point to the advanced 802.1Q page.
    VLAN_MODE_STATUS_TEMPLATES: ClassVar[dict[str, list]] = {}
    VLAN_MEMBERSHIP_TEMPLATES: ClassVar = []
    VLAN_MEMBERSHIP_SELECT_TEMPLATES: ClassVar = []
    VLAN_MEMBERSHIP_SET_TEMPLATES: ClassVar = []
    VLAN_PVID_STATUS_TEMPLATES: ClassVar = []
    VLAN_MEMBER_CODES: ClassVar[dict[VLANMember, str]] = {}
    # "jgs": VLAN writes are checked and verified against the VLAN page.
    VLAN_WRITE_STYLE: ClassVar = ""
    # Verify switch_port by reading the port status back.
    SWITCH_PORT_VERIFY_BY_STATUS: ClassVar = False
    PORT_SETTINGS_TEMPLATES: ClassVar = []
    IP_CONFIG_TEMPLATES: ClassVar = []
    IP_CONFIG_SET_TEMPLATES: ClassVar = []
    PASSWORD_CHANGE_TEMPLATES: ClassVar = []
    INITIAL_PASSWORD_HASH_TEMPLATES: ClassVar = []

    def __init__(self) -> None:
        """Empty contructor."""

    def get_autodetect_funcs(self) -> list:
        """Return list with detection functions."""
        return self.CHECKS_AND_RESULTS

    def get_switch_port_data(self, port: int, state: str) -> dict:
        """Return dict with form fields for switching a port (enable/disable)."""
        del port, state
        return {}

    def get_switch_poe_port_data(self, poe__port: int, state: str) -> dict:
        """Return empty dict. Implement on model level."""
        del poe__port, state
        return {}

    def get_power_cycle_poe_port_data(self, poe_port: int) -> dict:
        """Return empty dict. Implement on model level."""
        del poe_port
        return {}

    def has_led_switch(self) -> bool:
        """Return true when front panel LED can be switched."""
        return bool(self.SWITCH_LED_TEMPLATES)

    def get_switch_led_data(self, state: str) -> dict:
        """Return empty dict. Implement on model level."""
        del state
        return {}

    def get_vlan_mode_data(self, mode: str) -> dict:
        """Return empty dict. Implement on model level."""
        del mode
        return {}

    def get_advanced_vlan_data(  # noqa: PLR0913
        self,
        action: str,
        vlan_id: int,
        *,
        vlan_name: str | None = None,
        ports_config: str | list | None = None,
        voice_vlan: bool = False,
        voice_cos: int = 6,
    ) -> dict:
        """Return empty dict. Implement on model level."""
        del action
        del vlan_id
        del vlan_name
        del ports_config
        del voice_vlan
        del voice_cos
        return {}

    def get_pvid_data(self, port_idx: int, vlan_id: int) -> dict:
        """Return empty dict. Implement on model level."""
        del port_idx
        del vlan_id
        return {}

    def has_reboot_button(self) -> bool:
        """Return true when switch reboot is supported."""
        return bool(self.SWITCH_REBOOT_TEMPLATES)

    def has_vlan_support(self) -> bool:
        """Return true when VLAN management is supported."""
        return bool(
            self.VLAN_STATUS_TEMPLATES
            and self.VLAN_MODE_SET_TEMPLATES
            and self.VLAN_ADVANCED_SET_TEMPLATES
            and self.VLAN_PVID_SET_TEMPLATES
        )

    def has_vlan_status(self) -> bool:
        """Return true when the VLAN configuration can be read."""
        return bool(self.VLAN_STATUS_TEMPLATES)

    def has_ip_config_status(self) -> bool:
        """Return true when the IP/DHCP configuration can be read."""
        return bool(self.IP_CONFIG_TEMPLATES)

    def has_port_naming(self) -> bool:
        """Return true when ports can be renamed."""
        return bool(self.PORT_SETTINGS_TEMPLATES)

    def has_ip_config(self) -> bool:
        """Return true when IP/DHCP can be read or changed."""
        return bool(self.IP_CONFIG_TEMPLATES and self.IP_CONFIG_SET_TEMPLATES)

    def has_password_change(self) -> bool:
        """Return true when the admin password can be changed."""
        return bool(self.PASSWORD_CHANGE_TEMPLATES)

    def get_password_change_data(self, old_password: str, new_password: str) -> dict:
        """Build form data for change_password.cgi (Base64-encoded passwords)."""
        import base64  # noqa: PLC0415

        return {
            "oldPasswd": base64.b64encode(old_password.encode()).decode(),
            "newPasswd": base64.b64encode(new_password.encode()).decode(),
        }

    def get_ip_config_data(
        self,
        dhcp: bool,  # noqa: FBT001
        ip_address: str,
        subnet_mask: str,
        gateway: str,
    ) -> dict:
        """Build form data for ip_dhcp.cgi POST."""
        return {
            "dhcpMode": "1" if dhcp else "0",
            "ip_address": ip_address,
            "subnet_mask": subnet_mask,
            "gateway_address": gateway,
        }

    def get_port_settings_data(  # noqa: PLR0913
        self,
        port: int,
        *,
        description: str,
        speed: int,
        flow_control: int,
        ingress_rate: int,
        egress_rate: int,
        priority: int,
    ) -> dict:
        """Build form data for the port_status.cgi POST."""
        return {
            f"port{port}": "checked",
            "DESCRIPTION": description,
            "SPEED": str(speed),
            "FLOW_CONTROL": str(flow_control),
            "IngressRate": str(ingress_rate),
            "EgressRate": str(egress_rate),
            "priority": str(priority),
        }


class GS105E(AutodetectedSwitchModel):
    """Definition for Netgear GS105E model."""

    MODEL_NAME = "GS105E"
    PORTS = 5
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS105E"]),
    ]


class GS105Ev2(AutodetectedSwitchModel):
    """Definition for Netgear GS105Ev2 model."""

    MODEL_NAME = "GS105Ev2"
    PORTS = 5
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS105Ev2"]),
    ]
    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/portStatistics.cgi",
        }
    ]
    PORT_STATUS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/status.cgi",
        }
    ]
    SWITCH_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/status.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]
    SWITCH_REBOOT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/device_reboot.cgi",
            "params": {"CBox": "literal:on", "hash": "_client_hash"},
        }
    ]
    LOGOUT_TEMPLATES: ClassVar = [{"method": "get", "url": "http://{ip}/logout.cgi"}]

    def get_switch_port_data(self, port: int, state: str) -> dict:
        """Build form data for switching port state via SPEED field."""
        return {
            f"port{port}": "checked",
            "SPEED": 1 if state == "on" else 2,
        }


class GS105PE(GS105Ev2):
    """Definition for Netgear GS105PE model. Inherits port switching from GS105Ev2."""

    MODEL_NAME = "GS105PE"
    PORTS = 5
    SWITCH_REBOOT_TEMPLATES: ClassVar = []
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS105PE"]),
    ]


class GS108E(AutodetectedSwitchModel):
    """Definition for Netgear GS108E model."""

    MODEL_NAME = "GS108E"
    PORTS = 8
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS108E"]),
        (
            "parse_login_switchinfo_tag",
            ["GS308E - 8-Port Gigabit Ethernet Smart Managed Plus Switch"],
        ),
    ]
    ALLOWED_COOKIE_TYPES: ClassVar = ["GS108SID", "SID"]


class GS108Ev3(AutodetectedSwitchModel):
    """Definition for Netgear GS108Ev3 model."""

    MODEL_NAME = "GS108Ev3"
    PORTS = 8
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS108Ev3"]),
        (
            "parse_login_switchinfo_tag",
            [
                "GS108Ev3 - 8-Port Gigabit ProSAFE Plus Switch",
                "GS108Ev3 - 8-Port Gigabit Ethernet Smart Managed Plus Switch",
            ],
        ),
    ]
    SWITCH_REBOOT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/device_reboot.cgi",
            "params": {"CBox": "literal:on", "hash": "_client_hash"},
        }
    ]
    ALLOWED_COOKIE_TYPES: ClassVar = ["GS108SID", "SID"]
    SWITCH_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/status.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]
    # Read only: switch_info.htm also holds the switch name form.
    IP_CONFIG_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/switch_info.htm"}
    ]

    # Advanced 802.1Q VLAN overview (enable state + VLAN IDs).
    VLAN_STATUS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/8021qCf.htm"}
    ]
    # Checked in order when advanced 802.1Q is disabled.
    VLAN_MODE_STATUS_TEMPLATES: ClassVar[dict[str, list]] = {
        "bsc8021Q": [{"method": "get", "url": "http://{ip}/8021qBasic.htm"}],
        "bscPotBsd": [{"method": "get", "url": "http://{ip}/portBsdBsc.htm"}],
        "advPotBsd": [{"method": "get", "url": "http://{ip}/portBsdAdv.htm"}],
    }
    # Shows the tagged/untagged membership of one VLAN at a time.
    VLAN_MEMBERSHIP_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/8021qMembe.htm"}
    ]
    # Same request the web UI sends when another VLAN is picked in the
    # VLAN ID dropdown (VLAN_ID differs from VLAN_ID_HD, hiddenMem unchanged).
    VLAN_MEMBERSHIP_SELECT_TEMPLATES: ClassVar = [
        {"method": "post", "url": "http://{ip}/8021qMembe.cgi"}
    ]
    VLAN_PVID_STATUS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/portPVID.htm"}
    ]

    # Write requests. Form fields are taken from the page loaded before
    # (as the browser submits them); only the changed fields are replaced.
    # Changing the mode erases the whole VLAN configuration of the switch.
    VLAN_MODE_SET_TEMPLATES: ClassVar = [
        {"mode": "adv8021Q", "method": "post", "url": "http://{ip}/8021qCf.cgi"},
        {"mode": "bsc8021Q", "method": "post", "url": "http://{ip}/8021qBasic.cgi"},
        {
            "mode": "bscPotBsd",
            "method": "post",
            "url": "http://{ip}/portBasedBasic.cgi",
        },
        {
            "mode": "advPotBsd",
            "method": "post",
            "url": "http://{ip}/portBasedAdvanced.cgi",
        },
    ]
    # Add/Delete VLAN IDs on the overview page.
    VLAN_ADVANCED_SET_TEMPLATES: ClassVar = [
        {"method": "post", "url": "http://{ip}/8021qCf.cgi"}
    ]
    VLAN_MEMBERSHIP_SET_TEMPLATES: ClassVar = [
        {"method": "post", "url": "http://{ip}/8021qMembe.cgi"}
    ]
    VLAN_PVID_SET_TEMPLATES: ClassVar = [
        {"method": "post", "url": "http://{ip}/portPVID.cgi"}
    ]
    # hiddenMem codes of 8021qMembe.htm; tagged/untagged are swapped
    # compared to the GS30x series (VLANMember.web_code).
    VLAN_MEMBER_CODES: ClassVar[dict[VLANMember, str]] = {
        VLANMember.UNTAGGED: "1",
        VLANMember.TAGGED: "2",
        VLANMember.EXCLUDED: "3",
    }

    def get_switch_port_data(self, port: int, state: str) -> dict:
        """
        Build form data for switching a port via the SPEED field.

        SPEED 1 = Auto, 2 = Disable. The connector adds the port's current
        FLOW_CONTROL, as the web UI does when a port is ticked.
        """
        return {
            f"port{port}": "checked",
            "SPEED": 1 if state == "on" else 2,
        }


class GS108Ev4(AutodetectedSwitchModel):
    """Definition for Netgear GW108Ev4 model."""

    MODEL_NAME = "GS108Ev4"
    PORTS = 8
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS108Ev4"]),
    ]
    SWITCH_INFO_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/dashboard.cgi"}
    ]
    PORT_STATUS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/dashboard.cgi"}
    ]
    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/portStatistics.cgi",
            "params": {"hash": "_client_hash"},
        },
    ]
    ALLOWED_COOKIE_TYPES: ClassVar = ["GS108SID", "SID"]


class GS108PEv3(AutodetectedSwitchModel):
    """Definition for Netgear GS108PEv3 model."""

    MODEL_NAME = "GS108PEv3"
    PORTS = 8
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS108PEv3"]),
        (
            "parse_login_switchinfo_tag",
            [
                "GS108PEv3 - 8-Port Gigabit ProSAFE Plus Switch",
                "GS108PEv3 - 8-Port Gigabit Ethernet Smart Managed Plus Switch",
            ],
        ),
    ]
    ALLOWED_COOKIE_TYPES: ClassVar = ["GS108SID", "SID"]


class GS305E(AutodetectedSwitchModel):
    """Definition for Netgear GS305E model."""

    MODEL_NAME = "GS305E"
    PORTS = 5
    ALLOWED_COOKIE_TYPES: ClassVar = ["SID"]

    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS305E"]),
    ]

    SWITCH_INFO_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/switch_info.cgi"},
    ]

    PORT_STATUS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/status.cgi"},
    ]

    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/portStatistics.cgi"},
    ]

    SWITCH_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/status.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]

    def get_switch_port_data(self, port: int, state: str) -> dict:
        """Build form data for switching port state via SPEED field."""
        return {
            f"port{port}": "checked",
            "SPEED": 1 if state == "on" else 2,
        }


class GS308E(AutodetectedSwitchModel):
    """Definition for Netgear GS308E model."""

    MODEL_NAME = "GS308E"
    PORTS = 8
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS308E"]),
        (
            "parse_login_switchinfo_tag",
            [
                "GS308E - 8-Port Gigabit ProSAFE Plus Switch",
                "GS308E - 8-Port Gigabit Ethernet Smart Managed Plus Switch",
            ],
        ),
    ]
    ALLOWED_COOKIE_TYPES: ClassVar = ["GS108SID", "SID"]


class GS308Ev4(GS108Ev4):
    """Definition for Netgear GS308Ev3 model."""

    MODEL_NAME = "GS308Ev4"
    PORTS = 8
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS308Ev4"]),
    ]
    SWITCH_REBOOT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/device_reboot.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]
    ALLOWED_COOKIE_TYPES: ClassVar = ["SID"]


class EMxSeries(AutodetectedSwitchModel):
    """Parent class definition for Netgear GSxxxEMX and XSxxxEM models."""

    LOGIN_TEMPLATE: ClassVar = {
        "method": "post",
        "url": "http://{ip}/homepage.html",
        "params": {"LoginPassword": "_password_hash"},
    }
    ALLOWED_COOKIE_TYPES: ClassVar = ["gambitCookie"]
    SWITCH_INFO_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/sysInfo.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    PORT_STATUS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/port_settings.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/interface_stats.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    LOGOUT_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/logout.html",
            "params": {"Gambit": "_gambit"},
        }
    ]


class GS110EMX(EMxSeries):
    """Definition for Netgear GS110EMX model."""

    MODEL_NAME = "GS110EMX"
    PORTS = 10
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS110EMX"]),
    ]
    SWITCH_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/iss/specific/port_settings.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    SWITCH_PORT_DESCRIPTION_FIELD: ClassVar = "PORT_DESCRIPTION"
    SWITCH_PORT_FLOW_CONTROL_FIELD: ClassVar = "FLOW_CONTROL_MODE"
    SWITCH_PORT_FLOW_CONTROL_VALUES: ClassVar = {True: 4, False: 1}

    def get_switch_port_data(self, port: int, state: str) -> dict:
        """
        Build form data for enabling/disabling a port.

        Mirrors sendPortStatusForm() in the switch's function.js:
        PORT_CTRL_MODE/DUPLEX/SPEED is 1/0/0 for Auto and 3/0/0 for Disable.
        switch_port() fills in the current description and flow control.
        """
        return {
            "PORT_NO": f"{port};",
            "PORT_DESCRIPTION": "",
            "PORT_CTRL_MODE": 1 if state == "on" else 3,
            "PORT_CTRL_DUPLEX": 0,
            "PORT_CTRL_SPEED": 0,
            "ACTION": "apply",
        }


class XS512EM(EMxSeries):
    """Definition for Netgear XS512EM model."""

    MODEL_NAME = "XS512EM"
    PORTS = 12
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["XS512EM"]),
    ]


class GS810EMX(EMxSeries):
    """Definition for Netgear GS810EMX (Nighthawk SX10) model."""

    MODEL_NAME = "GS810EMX"
    PORTS = 10
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS810EMX"]),
    ]


class XS716E(AutodetectedSwitchModel):
    """Netgear XS716E (16x 10G + 1 combo SFP+, no PoE, both hw revisions)."""

    # Web UI (firmware V1.6.0.x) identifies both v1 and v2 as "XS716E".
    # Login posts to login.cgi with hex_hmac_md5 (no rand) plus a csrftoken.

    MODEL_NAME = "XS716E"
    PORTS = 16
    POE_PORTS: ClassVar = []
    # session cookie is named after the model, e.g. "XS716E=000031FF..."
    ALLOWED_COOKIE_TYPES: ClassVar = ["XS716E"]

    CRYPT_FUNCTION: ClassVar = "hex_hmac_md5"
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [False]),
        ("parse_login_title_tag", ["XS716E"]),
    ]

    LOGIN_TEMPLATE: ClassVar = {
        "method": "post",
        "url": "http://{ip}/login.cgi",
        "params": {
            "csrftoken": "_login_csrf_token",
            "password": "_password_hash",
        },
    }

    SWITCH_INFO_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/system.htm"},
    ]
    PORT_STATUS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/portconf.htm"},
    ]
    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/statist.htm"},
    ]
    LOGOUT_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/logout.cgi"},
    ]


class GS30xSeries(AutodetectedSwitchModel):
    """Parent class definition for Netgear GS30x series."""

    SWITCH_INFO_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/dashboard.cgi"}
    ]
    SWITCH_LED_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/port_led.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]
    PORT_STATUS_TEMPLATES: ClassVar = SWITCH_INFO_TEMPLATES
    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/portStatistics.cgi"}
    ]
    POE_PORT_CONFIG_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/PoEPortConfig.cgi"}
    ]
    SWITCH_POE_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/PoEPortConfig.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]
    CYCLE_POE_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/PoEPortConfig.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]
    POE_PORT_STATUS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/getPoePortStatus.cgi"}
    ]

    SWITCH_REBOOT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/device_reboot.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]

    VLAN_STATUS_TEMPLATES: ClassVar = [{"method": "get", "url": "http://{ip}/vlan.cgi"}]

    VLAN_MODE_SET_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/vlanMod.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]

    VLAN_ADVANCED_SET_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/8021qAdvanced.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]

    VLAN_PVID_SET_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/portPVID.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]

    PORT_SETTINGS_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/port_status.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]

    IP_CONFIG_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/ip_dhcp.cgi"}
    ]

    IP_CONFIG_SET_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/ip_dhcp.cgi",
            "params": {"hash": "_client_hash"},
        }
    ]

    PASSWORD_CHANGE_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/change_password.cgi",
            "params": {"hash": "_client_hash"},
            # In factory-default state the CGI 404s without this Referer;
            # harmless once a non-default password is set.
            "headers": {"Referer": "http://{ip}/index.cgi"},
        }
    ]

    # Used after first login on a factory-fresh switch, when the
    # regular dashboard.cgi page just redirects to /index.cgi and no
    # client_hash can be extracted from it.
    INITIAL_PASSWORD_HASH_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/changeDefPwdCk.cgi",
            "headers": {"Referer": "http://{ip}/index.cgi"},
        }
    ]

    def get_switch_poe_port_data(
        self, poe_port: int, state: str, current: dict[str, str] | None = None
    ) -> dict:
        """Fill dict with form fields for switching a PoE port."""
        if current:
            return self._poe_port_data_from_current(poe_port, state, current)
        return {
            "ACTION": "Apply",
            "portID": poe_port - 1,
            "ADMIN_MODE": 1 if state == "on" else 0,
            "PORT_PRIO": 0,
            "POW_MOD": 3,
            "POW_LIMT_TYP": 0,
            "DETEC_TYP": 2,
            "DISCONNECT_TYP": 2,
        }

    @staticmethod
    def _poe_port_data_from_current(
        poe_port: int, state: str, current: dict[str, str]
    ) -> dict:
        """Fill dict with form fields, keeping the current PoE settings."""
        data = {
            "ACTION": "Apply",
            "portID": poe_port - 1,
            "ADMIN_MODE": 1 if state == "on" else 0,
            "PORT_PRIO": current["port_prio"],
            "POW_MOD": current["pwr_mode"],
            "POW_LIMT_TYP": current["pwr_limit_type"],
        }
        if current["pwr_limit_type"] == POE_POWER_LIMIT_TYPE_USER:
            data["POW_LIMT"] = current["pwr_limit"]
        data["DETEC_TYP"] = current["detec_type"]
        data["DISCONNECT_TYP"] = current["longer_detect"]
        return data

    def get_power_cycle_poe_port_data(self, poe_port: int) -> dict:
        """Return empty dict. Implement on model level."""
        return {
            "ACTION": "Reset",
            "port" + str(poe_port - 1): "checked",
        }

    def get_switch_led_data(self, state: str) -> dict:
        """Return empty dict. Implement on model level."""
        return {
            "portled": 0 if state == "on" else 2,
        }

    def get_vlan_mode_data(self, mode: str) -> dict:
        """Return empty dict. Implement on model level."""
        available_modes = ["noVlan", "bscPotBsd", "advPotBsd", "bsc8021Q", "adv8021Q"]
        try:
            mode = available_modes.index(mode)
        except ValueError as e:
            message = f'Mode "{mode}" not in {available_modes}.'
            raise UnknownVLANModeError(message) from e
        return {"VLAN_MOD": str(mode)}

    def get_advanced_vlan_data(  # noqa: PLR0913
        self,
        action: str,
        vlan_id: int,
        *,
        vlan_name: str | None = None,
        ports_config: str | list | None = None,
        voice_vlan: bool = False,
        voice_cos: int = 6,
    ) -> dict:
        """Return empty dict. Implement on model level."""
        data = {"ACTION": action, "VLAN_ID": str(vlan_id)}
        if action in ["Add", "Apply"]:
            # There can only be one voice vlan, setting another one
            # will change it to current one.
            max_voice_cos = 7
            if voice_cos < 0 or voice_cos > max_voice_cos:
                message = f"CoS ({voice_cos}) is not in [0;7]."
                raise InvalidVLANVoiceCoSError(message)

            if not vlan_name:
                message = "A VLAN name is required when adding or updating VLAN."
                raise InvalidAdvancedVLANActionError(message)

            if not ports_config:
                message = "Port configuration is required when adding or updating VLAN."
                raise InvalidAdvancedVLANActionError(message)

            if isinstance(ports_config, list):
                ports_config = "".join(x[0] for x in ports_config)

            if isinstance(ports_config, str):
                # Already-numeric form ("1"/"2"/"3") is also accepted;
                # the isdigit() check below validates either way.
                with suppress(ValueError):
                    ports_config = "".join(VLANMember(c).web_code for c in ports_config)

            if not ports_config.isdigit():
                message = (
                    "Invalid format for port config "
                    "- there is leftover alpha characters."
                )
                raise InvalidAdvancedVLANActionError(message)

            if len(ports_config) != self.PORTS:
                message = (
                    "Invalid port config - there should "
                    f"be {self.PORTS} ports, received {len(ports_config)}."
                )
                raise InvalidAdvancedVLANActionError(message)

            data.update(
                {
                    "vlanNum": str(99),  # It seems like it is only used by the UI
                    "VLAN_NAME": vlan_name,
                    "hiddenMem": ports_config,
                    "voiceVLANID": str(int(voice_vlan)),
                    "voiceVlanCos": str(voice_cos),
                }
            )
            return data
        if action == "Delete":
            return data
        message = f'Action "{action}" is not a known or implemented command.'
        raise InvalidAdvancedVLANActionError(message)

    def get_pvid_data(self, port_idx: int, vlan_id: int) -> dict:
        """Return empty dict. Implement on model level."""
        if port_idx > self.PORTS or port_idx < 1:
            message = f"Invalid port, it should be between 1 and {self.PORTS}."
            raise PortNumberOutofRangeError(message)

        return {"PORT": str(port_idx), "PVID": str(vlan_id)}


class GS30xEPxSeries(GS30xSeries):
    """Parent class definition for Netgear GS30xEPx series."""

    def get_switch_poe_port_data(
        self, poe_port: int, state: str, current: dict[str, str] | None = None
    ) -> dict:
        """Fill dict with form fields for switching a PoE port."""
        if current:
            return self._poe_port_data_from_current(poe_port, state, current)
        return {
            "ACTION": "Apply",
            "portID": poe_port - 1,
            "ADMIN_MODE": 1 if state == "on" else 0,
            "PORT_PRIO": 0,
            "POW_MOD": 3,
            "POW_LIMT_TYP": 2,
            "DETEC_TYP": 2,
            "DISCONNECT_TYP": 2,
        }


class GS305EP(GS30xEPxSeries):
    """Definition for Netgear GS305EP model."""

    MODEL_NAME = "GS305EP"
    PORTS = 5
    POE_PORTS: ClassVar = [1, 2, 3, 4]
    POE_MAX_POWER_ALL_PORTS = 63
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS305EP"]),
    ]


class GS305EPP(GS30xEPxSeries):
    """Definition for Netgear GS305EPP model."""

    MODEL_NAME = "GS305EPP"
    PORTS = 5
    POE_PORTS: ClassVar = [1, 2, 3, 4]
    POE_MAX_POWER_ALL_PORTS = 120
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS305EPP"]),
    ]


class GS308EP(GS30xSeries):
    """Definition for Netgear GS308EP model."""

    MODEL_NAME = "GS308EP"
    PORTS = 8
    POE_PORTS: ClassVar = [1, 2, 3, 4, 5, 6, 7, 8]
    POE_MAX_POWER_ALL_PORTS = 62
    PRESERVE_POE_SETTINGS = True
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS308EP"]),
    ]


class GS308EPP(GS30xEPxSeries):
    """Definition for Netgear GS308EP model."""

    MODEL_NAME = "GS308EPP"
    PORTS = 8
    POE_PORTS: ClassVar = [1, 2, 3, 4, 5, 6, 7, 8]
    POE_MAX_POWER_ALL_PORTS = 123
    PRESERVE_POE_SETTINGS = True
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS308EPP"]),
    ]


class GS108EPP(GS30xEPxSeries):
    """Definition for Netgear GS108EPP model."""

    MODEL_NAME = "GS108EPP"
    PORTS = 8
    POE_PORTS: ClassVar = [1, 2, 3, 4, 5, 6, 7, 8]
    POE_MAX_POWER_ALL_PORTS = 123
    PRESERVE_POE_SETTINGS = True
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS108EPP"]),
    ]
    IP_CONFIG_SET_TEMPLATES: ClassVar = []


class GS108EP(GS30xEPxSeries):
    """Definition for Netgear GS108EP model."""

    MODEL_NAME = "GS108EP"
    PORTS = 8
    POE_PORTS: ClassVar = [1, 2, 3, 4, 5, 6, 7, 8]
    POE_MAX_POWER_ALL_PORTS = 62
    PRESERVE_POE_SETTINGS = True
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS108EP"]),
    ]
    IP_CONFIG_SET_TEMPLATES: ClassVar = []


class GS316Series(GS30xSeries):
    """Parent class definition for Netgear GS316xx models."""

    PORTS = 16
    POE_PORTS: ClassVar = [
        1,
        2,
        3,
        4,
        5,
        6,
        7,
        8,
        9,
        10,
        11,
        12,
        13,
        14,
        15,
    ]
    POE_SCHEDULING = False  # True
    LOGIN_TEMPLATE: ClassVar = {
        "method": "post",
        "url": "http://{ip}/homepage.html",
        "params": {"LoginPassword": "_password_hash"},
    }
    ALLOWED_COOKIE_TYPES: ClassVar = ["gambitCookie"]
    SWITCH_INFO_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/dashboard.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    SWITCH_LED_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/iss/specific/leds.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    PORT_STATUS_TEMPLATES: ClassVar = SWITCH_INFO_TEMPLATES
    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/interface_stats.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    POE_PORT_CONFIG_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/poePortConf.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    SWITCH_POE_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/iss/specific/poePortConf.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    CYCLE_POE_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/iss/specific/poePortConf.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    POE_PORT_STATUS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/poePortStatus.html",
            "params": {"Gambit": "_gambit", "GetData": "literal:TRUE"},
        }
    ]
    LOGOUT_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/logout.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    SWITCH_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/iss/specific/dashboard.html",
            "params": {"Gambit": "_gambit"},
        }
    ]
    SWITCH_REBOOT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/iss/specific/sys_reload.html",
            "params": {"Gambit": "_gambit", "ACTION": "literal:Reload"},
        }
    ]

    # GS316* uses a different web UI (iss/specific/*.html) than the
    # GS305/308 family, so the GS30xSeries CGI endpoints + DOM
    # assumptions for VLAN, port-settings, IP/DHCP, and the password
    # change/factory-hash pages do not apply. Disable until verified
    # against the GS316 firmware.
    VLAN_STATUS_TEMPLATES: ClassVar = []
    VLAN_MODE_SET_TEMPLATES: ClassVar = []
    VLAN_ADVANCED_SET_TEMPLATES: ClassVar = []
    VLAN_PVID_SET_TEMPLATES: ClassVar = []
    PORT_SETTINGS_TEMPLATES: ClassVar = []
    IP_CONFIG_TEMPLATES: ClassVar = []
    IP_CONFIG_SET_TEMPLATES: ClassVar = []
    PASSWORD_CHANGE_TEMPLATES: ClassVar = []
    INITIAL_PASSWORD_HASH_TEMPLATES: ClassVar = []

    def get_switch_port_data(self, port: int, state: str) -> dict:
        """Build form data for enabling/disabling a port (PORT_CTRL_MODE 1/3)."""
        return {
            "TYPE": "portInfo",
            "PORT_NO": port,
            "PORT_NAME": "",
            "INGRESS": "NOTSET",
            "EGRESS": "NOTSET",
            "FLOW_CONTROL": "NOTSET",
            "PORT_CTRL_MODE": 1 if state == "on" else 3,
            "COLOR1G": "NOTSET",
            "COLOR100M": "NOTSET",
            "FREQUENCY": -1,
            "BRIGHTNESS": "undefined",
            "STATUS": 0,
        }

    def get_switch_poe_port_data(self, poe_port: int, state: str) -> dict:
        """Fill dict with form fields for switching a PoE port."""
        return {
            "TYPE": "submitPoe",
            "PORT_NO": poe_port,
            "POWER_LIMIT_VALUE": 300,
            "PRIORITY": "NOTSET",
            "POWER_MODE": "NOTSET",
            "POWER_LIMIT_TYPE": "NOTSET",
            "DETECTION": "NOTSET",
            "ADMIN_STATE": 1 if state == "on" else 0,
            "DISCONNECT_TYPE": "NOTSET",
        }

    def get_power_cycle_poe_port_data(self, poe_port: int) -> dict:
        """Return form fields for PoE port cycle."""
        if poe_port not in self.POE_PORTS:
            message = f"Port number {poe_port} out of range."
            raise PortNumberOutofRangeError(message)
        poeport_string = ["0"] * len(self.POE_PORTS)
        poeport_string[poe_port - 1] = "1"
        return {
            "TYPE": "resetPoe",
            "PoePort": "".join(poeport_string),
        }

    def get_switch_led_data(self, state: str) -> dict:
        """Return empty dict. Implement on model level."""
        return {
            "PORT_LED_STATUS": 1 if state == "on" else 0,
        }


class GS316EP(GS316Series):
    """Definition for Netgear GS316EP model."""

    MODEL_NAME = "GS316EP"
    POE_MAX_POWER_ALL_PORTS = 180
    POE_MAX_POWER_SINGLE_PORT = 30
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS316EP"]),
    ]


class GS316EPP(GS316EP):
    """Definition for Netgear GS316EPP model."""

    MODEL_NAME = "GS316EPP"
    POE_MAX_POWER_ALL_PORTS = 231
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GS316EPP"]),
    ]


class JGSxxxSeries(AutodetectedSwitchModel):
    """Parent class definition for Netgear JGSxxx models."""

    CRYPT_FUNCTION: ClassVar = "hex_hmac_md5"
    LOGIN_TEMPLATE: ClassVar = {
        "method": "post",
        "url": "http://{ip}/login.htm",
        "params": {
            "submitId": "literal:pwdLogin",
            "password": "_password_hash",
            "submitEnd": "literal:",
        },
    }
    SWITCH_INFO_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/config/status_switch_info.htm",
        },
    ]
    PORT_STATUS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/config/status_status.htm",
        },
    ]
    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/config/monitoring_port_statistics.htm",
        }
    ]


class JGS516PE(JGSxxxSeries):
    """Definition for Netgear JGS516PE model."""

    MODEL_NAME = "JGS516PE"
    PORTS = 16
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [False]),
        ("parse_first_script_tag", ["JGS516PE"]),
    ]


class JGS524Ev2(JGSxxxSeries):
    """Definition for Netgear JGS524Ev2 model."""

    MODEL_NAME = "JGS524Ev2"
    PORTS = 24
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [False]),
        ("parse_first_script_tag", ["JGS524Ev2"]),
    ]

    # Every form is built by jsFuncs.js createSubmitForm(): submitId and
    # secureRand first, the page's fields, submitEnd last. secureRand is the
    # session token also used as client hash.
    _SECURE_RAND: ClassVar = {"secureRand": "_client_hash"}

    SWITCH_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/config/status_status.htm",
            "params": _SECURE_RAND,
        }
    ]
    # The switch confirms nothing in its reply; read the port status back.
    SWITCH_PORT_VERIFY_BY_STATUS: ClassVar = True
    SWITCH_PORT_DESCRIPTION_FIELD: ClassVar = "description"
    SWITCH_PORT_FLOW_CONTROL_FIELD: ClassVar[str | None] = None  # flow 255 = keep
    # Read only: IP settings are part of sysGeneInfor on the switch info page.
    IP_CONFIG_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/config/status_switch_info.htm"}
    ]

    # The advanced 802.1Q page holds mode, all VLAN memberships and PVIDs.
    VLAN_STATUS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/config/dot1based_advanced_vlan_conf.htm"}
    ]
    VLAN_MODE_SET_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/config/dot1based_advanced_vlan_conf.htm",
            "params": _SECURE_RAND,
        }
    ]
    VLAN_ADVANCED_SET_TEMPLATES: ClassVar = VLAN_MODE_SET_TEMPLATES
    VLAN_MEMBERSHIP_SET_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/config/dot1based_advanced_vlan_membership.htm",
            "params": _SECURE_RAND,
        }
    ]
    VLAN_PVID_SET_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/config/dot1based_advanced_pvid.htm",
            "params": _SECURE_RAND,
        }
    ]
    # VLAN writes are built from the state read before (see connector).
    VLAN_WRITE_STYLE: ClassVar = "jgs"

    @staticmethod
    def _jgs_form(submit_id: str, fields: list[tuple[str, str]]) -> dict:
        """Form data in the order the web UI submits it."""
        return {
            "submitId": submit_id,
            "secureRand": "",
            **dict(fields),
            "submitEnd": "",
        }

    def get_switch_port_data(self, port: int, state: str) -> dict:
        """
        Build form data for switching a port on status_status.htm.

        speed 0 = Disable, 1 = Auto; flow 255 = unchanged. The connector puts
        the port's current description into 'description' (sent by the UI).
        """
        return self._jgs_form(
            "sysStatus",
            [
                ("speed", "1" if state == "on" else "0"),
                ("flow", "255"),
                ("description", ""),
                ("port", str(port)),
            ],
        )

    def get_vlan_mode_data(self, mode: str) -> dict:
        """Enable (adv8021Q) or disable (noVlan) advanced 802.1Q VLAN."""
        values = {"adv8021Q": "Enable", "noVlan": "Disable"}
        if mode not in values:
            message = f'Mode "{mode}" not in {list(values)}.'
            raise UnknownVLANModeError(message)
        return self._jgs_form(
            "vlanDot1VidCfg",
            [
                ("aDot1VLAN", values[mode]),
                ("changeType", "1"),
                ("confirmOK", "0"),
                ("addVid", ""),
            ],
        )

    def get_add_vlan_id_data(self, vlan_id: int) -> dict:
        """Add a VLAN ID (as addVID() submits it)."""
        return self._jgs_form(
            "vlanDot1VidCfg",
            [("changeType", "0"), ("confirmOK", "0"), ("addVid", str(vlan_id))],
        )

    def get_delete_vlan_id_data(self, vlan_id: int) -> dict:
        """Delete a VLAN ID (as confirmToDelVid() submits it)."""
        return self._jgs_form(
            "vlanDot1VidCfg", [("changeType", "0"), ("delVid", str(vlan_id))]
        )

    def get_vlan_membership_data(self, vlan_id: int, ports_config: str) -> dict:
        """Membership as bitmasks: port n is bit 1 << n."""
        member = sum(1 << p for p, m in enumerate(ports_config, 1) if m != "E")
        tag = sum(1 << p for p, m in enumerate(ports_config, 1) if m == "T")
        return self._jgs_form(
            "vlanDot1TagCfg",
            [("vid", str(vlan_id)), ("member", str(member)), ("tag", str(tag))],
        )

    def get_pvid_data(self, port_idx: int, vlan_id: int) -> dict:
        """Set the PVID of one port."""
        if port_idx > self.PORTS or port_idx < 1:
            message = f"Invalid port, it should be between 1 and {self.PORTS}."
            raise PortNumberOutofRangeError(message)
        return self._jgs_form(
            "vlanDot1PvidCfg", [("port", str(port_idx)), ("pvid", str(vlan_id))]
        )


class JGS524PE(JGSxxxSeries):
    """Definition for Netgear JGS524PE model."""

    MODEL_NAME = "JGS524PE"
    PORTS = 24
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [False]),
        ("parse_first_script_tag", ["JGS524PE"]),
    ]


class GS116Ev2(JGSxxxSeries):
    """Definition for Netgear GS116Ev2 model."""

    MODEL_NAME = "GS116Ev2"
    PORTS = 16
    POE_PORTS: ClassVar = []
    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [False]),
        ("parse_first_script_tag", ["GS116Ev2"]),
    ]

    # Same jsFuncs.js createSubmitForm() pattern as JGS524Ev2 (same firmware
    # family). Unverified against real GS116Ev2 hardware: no fixture/page
    # capture exists for this model yet (see #225). Port toggling may need
    # adjustment once a real capture is available.
    _SECURE_RAND: ClassVar = {"secureRand": "_client_hash"}

    SWITCH_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/config/status_status.htm",
            "params": _SECURE_RAND,
        }
    ]
    SWITCH_PORT_VERIFY_BY_STATUS: ClassVar = True
    SWITCH_PORT_DESCRIPTION_FIELD: ClassVar = "description"
    SWITCH_PORT_FLOW_CONTROL_FIELD: ClassVar[str | None] = None  # flow 255 = keep

    @staticmethod
    def _jgs_form(submit_id: str, fields: list[tuple[str, str]]) -> dict:
        """Form data in the order the web UI submits it."""
        return {
            "submitId": submit_id,
            "secureRand": "",
            **dict(fields),
            "submitEnd": "",
        }

    def get_switch_port_data(self, port: int, state: str) -> dict:
        """
        Build form data for switching a port on status_status.htm.

        speed 0 = Disable, 1 = Auto; flow 255 = unchanged. Modeled on
        JGS524Ev2; unverified against real GS116Ev2 hardware (see #225).
        """
        return self._jgs_form(
            "sysStatus",
            [
                ("speed", "1" if state == "on" else "0"),
                ("flow", "255"),
                ("description", ""),
                ("port", str(port)),
            ],
        )


class MS108EUP(AutodetectedSwitchModel):
    """Definition for Netgear MS108EUP model (Multi-Gig 8-Port PoE++ Ultra60)."""

    MODEL_NAME = "MS108EUP"
    PORTS = 8
    POE_PORTS: ClassVar = [1, 2, 3, 4, 5, 6, 7, 8]
    POE_MAX_POWER_ALL_PORTS = 230  # 230W total PoE budget
    POE_MAX_POWER_SINGLE_PORT = 60  # Ultra60 PoE++

    AUTODETECT_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/wmi/login"},
    ]

    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["MS108EUP"]),
    ]

    LOGIN_TEMPLATE: ClassVar = {
        "method": "post",
        "url": "http://{ip}/homepage.html",
        "params": {"LoginPassword": "_password_hash"},
    }
    ALLOWED_COOKIE_TYPES: ClassVar = ["gambitCookie"]

    SWITCH_INFO_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/dashboard.html",
            "params": {"Gambit": "_gambit"},
        }
    ]

    SWITCH_LED_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/iss/specific/leds.html",
            "params": {"Gambit": "_gambit"},
        }
    ]

    PORT_STATUS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/dashboard.html",
            "params": {"Gambit": "_gambit"},
        }
    ]

    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/interface_stats.html",
            "params": {"Gambit": "_gambit"},
        }
    ]

    POE_PORT_CONFIG_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/poePortConf.html",
            "params": {"Gambit": "_gambit"},
        }
    ]

    SWITCH_POE_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/iss/specific/poePortConf.html",
            "params": {"Gambit": "_gambit"},
        }
    ]

    CYCLE_POE_PORT_TEMPLATES: ClassVar = [
        {
            "method": "post",
            "url": "http://{ip}/iss/specific/poePortConf.html",
            "params": {"Gambit": "_gambit"},
        }
    ]

    POE_PORT_STATUS_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/poePortStatus.html",
            "params": {"Gambit": "_gambit", "GetData": "literal:TRUE"},
        }
    ]

    LOGOUT_TEMPLATES: ClassVar = [
        {
            "method": "get",
            "url": "http://{ip}/iss/specific/logout.html",
            "params": {"Gambit": "_gambit"},
        }
    ]

    SWITCH_REBOOT_TEMPLATES: ClassVar = []

    def get_switch_poe_port_data(self, poe_port: int, state: str) -> dict:
        """Fill dict with form fields for switching a PoE port."""
        return {
            "TYPE": "submitPoe",
            "PORT_NO": poe_port,
            "POWER_LIMIT_VALUE": 600,  # 60W max for Ultra60
            "PRIORITY": "NOTSET",
            "POWER_MODE": "NOTSET",
            "POWER_LIMIT_TYPE": "NOTSET",
            "DETECTION": "NOTSET",
            "ADMIN_STATE": 1 if state == "on" else 0,
            "DISCONNECT_TYPE": "NOTSET",
        }

    def get_power_cycle_poe_port_data(self, poe_port: int) -> dict:
        """Return form fields for PoE port cycle."""
        if poe_port not in self.POE_PORTS:
            message = f"Port number {poe_port} out of range."
            raise PortNumberOutofRangeError(message)
        poeport_string = ["0"] * len(self.POE_PORTS)
        poeport_string[poe_port - 1] = "1"
        return {
            "TYPE": "resetPoe",
            "PoePort": "".join(poeport_string),
        }

    def get_switch_led_data(self, state: str) -> dict:
        """Return form fields for LED control."""
        return {
            "PORT_LED_STATUS": 1 if state == "on" else 0,
        }


class GSS108E(AutodetectedSwitchModel):
    """Definition for Netgear GSS108E model."""

    MODEL_NAME = "GSS108E"
    PORTS = 8
    POE_PORTS: ClassVar = []
    ALLOWED_COOKIE_TYPES: ClassVar = ["SID"]

    CHECKS_AND_RESULTS: ClassVar = [
        ("check_login_form_rand", [True]),
        ("parse_login_title_tag", ["GSS108E"]),
    ]

    # Mandatory request templates for interacting with the switch
    LOGIN_TEMPLATE: ClassVar = {
        "method": "post",
        "url": "http://{ip}/login.cgi",
        "params": {"password": "_password_hash"},
    }

    SWITCH_INFO_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/switch_info.cgi"},
    ]

    PORT_STATUS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/status.cgi"},
    ]

    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/portStatistics.cgi"},
    ]

    LOGOUT_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/logout.cgi"},
    ]


class MS3xxSeries(AutodetectedSwitchModel):
    """Parent class definition for Netgear MS3xx series (JSON REST API)."""

    API_TYPE: ClassVar = "json_rest"
    CHECKS_AND_RESULTS: ClassVar = []
    AUTODETECT_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/api/system/status"},
    ]
    LOGIN_TEMPLATE: ClassVar = {
        "method": "patch",
        "url": "http://{ip}/api/system/login",
    }
    LOGIN_SESSION_TEMPLATE: ClassVar = {
        "method": "post",
        "url": "http://{ip}/api/login_session",
    }
    SWITCH_INFO_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/api/system/status"},
    ]
    PORT_STATUS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/api/ports"},
    ]
    PORT_STATISTICS_TEMPLATES: ClassVar = [
        {"method": "get", "url": "http://{ip}/api/ports/statistics"},
    ]
    LOGOUT_TEMPLATES: ClassVar = []


class MS305E(MS3xxSeries):
    """Definition for Netgear MS305E model."""

    MODEL_NAME = "MS305E"
    PORTS = 5


class MS308E(MS3xxSeries):
    """Definition for Netgear MS308E model."""

    MODEL_NAME = "MS308E"
    PORTS = 8


MODELS = get_all_child_classes_list(AutodetectedSwitchModel, "MODEL_NAME")
