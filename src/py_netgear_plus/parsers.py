# Copyright 2026 Michiel Fokke and contributors.
# SPDX-License-Identifier: Apache-2.0.
"""Definitions of html parsers for Netgear Plus switches."""

import html as html_entities
import json
import logging
import re
from typing import Any, ClassVar

import requests
from lxml import html
from requests import Response

from .fetcher import BaseResponse
from .models import GS108Ev3 as GS108Ev3Model
from .models import VLANMember
from .utils import get_all_child_classes_dict

_LOGGER = logging.getLogger(__name__)

API_V2_CHECKS = {
    "bootloader": [
        "V1.00.01",
        "V1.00.02",
        "V1.00.03",
        "V2.06.01",
        "V2.06.02",
        "V2.06.03",
        "V1.6.0.2-VB",
        # Placeholder shown by units that hide the bootloader (GS108Ev3, GS108PEv3)
        "V0.00.00",
    ],
    "firmware": ["V2.06.17EN", "V2.06.24GR", "V2.06.24EN", "V1.6.0.17"],
}

POE_PORT_ENABLED_STATUS = ["enable", "aktiv"]

# GS31x series firmware reports 0xFFFF (65535 tenths of a watt = 6553.5W) as
# a placeholder for "no reading", not a real power draw (#87).
POE_OUTPUT_POWER_NO_READING = 6553.5


def create_page_parser(switch_model: str | None = None) -> Any:
    """Return the parser for the switch model."""
    if switch_model is None:
        return PageParser()
    if switch_model not in PARSERS:
        message = f"Model {switch_model} not supported by the parser."
        raise NetgearPlusPageParserModelNotSupportedError(message)
    return PARSERS[switch_model]()


def get_first_text(tree: html.HtmlElement, xpath: str) -> str:
    """Get the first text from an xpath."""
    try:
        return tree.xpath(xpath)[0].text
    except IndexError as error:
        message = f"XPath {xpath} not found."
        raise NetgearPlusPageParserError(message) from error


def get_first_value(tree: html.HtmlElement, xpath: str) -> str:
    """Get the first value from an xpath."""
    try:
        return tree.xpath(xpath)[0].value
    except IndexError as error:
        message = f"XPath {xpath} not found."
        raise NetgearPlusPageParserError(message) from error


def get_text_from_next_parent_element(tree: html.HtmlElement, xpath: str) -> str:
    """Get the first text from an xpath."""
    try:
        return tree.xpath(xpath)[0].getparent().getnext().text_content()
    except IndexError as error:
        message = f"XPath {xpath} not found."
        raise NetgearPlusPageParserError(message) from error


def _labelled_values(element: html.HtmlElement) -> dict[str, str]:
    """
    Map hid-txt label ids to their displayed value.

    GS30x pages lay out each cell as a "hid_info_title" div holding the
    label span, followed by a sibling div holding the value span.
    """
    values: dict[str, str] = {}
    for label in element.xpath('.//div[@class="hid_info_title"]/span[@class]'):
        title_div = label.getparent()
        value_div = title_div.getnext() if title_div is not None else None
        if value_div is None:
            continue
        spans = value_div.xpath("./span")
        text = (spans[0].text if spans else value_div.text) or ""
        values[(label.text or "").strip()] = text.strip()
    return values


def _to_int(value: str | None) -> int:
    """Convert a string to int, returning 0 on failure."""
    try:
        return int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return 0


def _to_float(value: str | None) -> float:
    """Convert a string to float, returning 0.0 on failure."""
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _to_optional_float(value: str | None) -> float | None:
    """Convert a string to float, returning None when missing or malformed."""
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _poe_text(wrap: html.HtmlElement, tag: str, css_class: str) -> str | None:
    """Return the stripped text of a PoE status element, or None if absent."""
    found = wrap.xpath(f'.//{tag}[contains(@class,"{css_class}")]')
    if not found or found[0].text is None:
        return None
    return found[0].text.strip() or None


def _parse_poe_class(text: str | None) -> int | None:
    """Extract PoE class from a 'ml003@4@' style string; None if unknown."""
    if not text:
        return None
    match = re.search(r"@(\d+)@", text)
    return int(match.group(1)) if match else None


def get_text_from_next_element(tree: html.HtmlElement, xpath: str) -> str:
    """Get the first text from an xpath."""
    try:
        return tree.xpath(xpath)[0].getnext().text_content()
    except IndexError as error:
        message = f"XPath {xpath} not found."
        raise NetgearPlusPageParserError(message) from error


def strip_duplex(text: str) -> str:
    """Strip duplex from text."""
    return re.sub(r"full|half", "", text, flags=re.IGNORECASE).strip()


# convert to int
def convert_to_int(
    lst: list,
    output_elems: int,
    base: int = 10,
    attr_name: str = "text",
) -> list:
    """Convert a list of objects to a list of integers."""
    new_lst = []
    for obj in lst:
        try:
            value = int(getattr(obj, attr_name), base)
        except (TypeError, ValueError):
            value = 0
        new_lst.append(value)

    if len(new_lst) < output_elems:
        diff = output_elems - len(new_lst)
        new_lst.extend([0] * diff)
    return new_lst


def combine_32bit_words(high_word: int, low_word: int) -> int:
    """Combine a high and low 32-bit word into a single 64-bit integer."""
    return high_word * 2**32 + low_word


class NetgearPlusPageParserError(Exception):
    """Base class for NetgearSwitchParser errors."""


class NetgearPlusPageParserModelNotSupportedError(NetgearPlusPageParserError):
    """Model not supported by the parser."""


class PageParser:
    """Base class for parsing Netgear Plus html pages."""

    def __init__(self) -> None:
        """Empty contructor."""
        self._switch_firmware = None
        self._switch_bootloader = None
        self._port_status = {}
        _LOGGER.debug("%s object initialized.", self.__class__.__name__)

    def parse_login_form_rand(self, page: Response | BaseResponse | None) -> str | None:
        """Return rand value from login page if present."""
        if page is not None and page.content:
            tree = html.fromstring(page.content)
            input_rand_elems = tree.xpath('//input[@id="rand"]')
            if input_rand_elems and input_rand_elems[0].value:
                return input_rand_elems[0].value
        _LOGGER.debug(
            "[PageParser.parse_login_form_rand] rand INPUT element not found."
        )
        return None

    def check_login_form_rand(self, page: Response | BaseResponse) -> bool:
        """Return true of rand value from login page is present."""
        return bool(self.parse_login_form_rand(page))

    def parse_login_csrf_token(
        self, page: Response | BaseResponse | None
    ) -> str | None:
        """Return csrftoken hidden field value from login page if present."""
        if page is not None and page.content:
            tree = html.fromstring(page.content)
            csrf_elems = tree.xpath('//input[@name="csrftoken"]')
            if csrf_elems and csrf_elems[0].value:
                return csrf_elems[0].value
        _LOGGER.debug(
            "[PageParser.parse_login_csrf_token] csrftoken INPUT element not found."
        )
        return None

    def parse_login_title_tag(self, page: Response | BaseResponse) -> str | None:
        """Return the title tag from the login page."""
        """For new firmwares V2.06.10, V2.06.17, V2.06.24."""
        if page is not None and page.content:
            tree = html.fromstring(page.content)
            title_elems = tree.xpath("//title")
            if title_elems and title_elems[0].text:
                return title_elems[0].text.replace("NETGEAR", "").strip()
        _LOGGER.debug("[PageParser.parse_login_title_tag] TITLE element not found.")
        return None

    def parse_login_switchinfo_tag(self, page: Response | BaseResponse) -> str | None:
        """Return the title tag from the login page."""
        """
        For old firmware V2.00.05, return ""
        or something like: "GS108Ev3 - 8-Port Gigabit ProSAFE Plus Switch".
        Newer firmwares contain that too.
        """
        if page is not None and page.content:
            tree = html.fromstring(page.content)
            switchinfo_elems = tree.xpath('//div[@class="switchInfo"]')
            if switchinfo_elems:
                return switchinfo_elems[0].text
        _LOGGER.debug(
            "[PageParser.parse_login_switchinfo_tag] "
            "DIV with class 'switchInfo' not found."
        )
        return None

    def parse_first_script_tag(self, page: Response | BaseResponse) -> str | None:
        """Parse script tag."""
        if page is not None and page.content:
            tree = html.fromstring(page.content)
            script_elems = tree.xpath("//script")
            if script_elems and script_elems[0].text:
                model_name = re.search("sysGeneInfor = '([^?]+)?", script_elems[0].text)
                if model_name:
                    try:
                        return model_name.group(1)
                    except IndexError:
                        pass
        _LOGGER.debug(
            "[PageParser.parse_script_tag] no sysGeneInfor in SCRIPT element found."
        )
        return None

    def parse_gambit_tag(self, page: Response | BaseResponse) -> str | None:
        """Parse Gambit form element."""
        # GS31xEP(P) series switches return the cookie value in a hidden form element
        if page is not None and page.content:
            tree = html.fromstring(page.content)
            gambit_elems = tree.xpath('//input[@name="Gambit"]')
            if gambit_elems and gambit_elems[0].value:
                return gambit_elems[0].value
        _LOGGER.debug("[PageParser.parse_gambit_tag] Gambit INPUT element not found.")
        return None

    def has_api_v2(self) -> bool:
        """Check if the switch has API v2."""
        if not self._switch_firmware or not self._switch_bootloader:
            error_message = (
                "Firmware or bootloader version not set. "
                "Call parse_switch_metadata first."
            )
            raise NetgearPlusPageParserError(error_message)
        match_bootloader = self._switch_bootloader in API_V2_CHECKS["bootloader"]
        match_firmware = self._switch_firmware in API_V2_CHECKS["firmware"]
        return match_bootloader or match_firmware

    def parse_switch_metadata(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse switch info from the html page."""
        tree = html.fromstring(page.content)

        switch_name = get_first_value(tree, '//input[@id="switch_name"]')
        switch_serial_number = get_first_text(tree, '//table[@id="tbl1"]/tr[3]/td[2]')

        # Detect Firmware (2nd xpath is for older firmware)
        self._switch_firmware = get_first_text(
            tree, '//table[@id="tbl1"]/tr[6]/td[2]'
        ) or get_first_text(tree, '//table[@id="tbl1"]/tr[4]/td[2]')

        self._switch_bootloader = get_first_text(tree, '//td[@id="loader"]')

        return {
            "switch_name": switch_name,
            "switch_serial_number": switch_serial_number,
            "switch_bootloader": self._switch_bootloader,
            "switch_firmware": self._switch_firmware,
        }

    def parse_client_hash(self, page: Response | BaseResponse) -> str | None:
        """Parse the client hash from the html page."""
        tree = html.fromstring(page.content)
        return get_first_value(tree, '//input[@name="hash"]')

    def parse_initial_password_hash(self, page: Response | BaseResponse) -> str | None:
        """Parse the hash served by the factory-state hash iframe."""
        del page
        raise NotImplementedError

    def parse_led_status(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse status of the front panel LEDs from the html page."""
        raise NotImplementedError

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status from the html page."""
        status_by_port = {}

        if self.has_api_v2():
            tree = html.fromstring(page.content)
            _port_elems = tree.xpath('//tr[@class="portID"]/td[2]')
            portstatus_elems = tree.xpath('//tr[@class="portID"]/td[3]')
            portspeed_elems = tree.xpath('//tr[@class="portID"]/td[4]')
            portconnectionspeed_elems = tree.xpath('//tr[@class="portID"]/td[5]')

            for port_nr in range(ports):
                try:
                    status_text = portstatus_elems[port_nr].text.strip()
                    modus_speed_text = portspeed_elems[port_nr].text.strip()
                    connection_speed_text = strip_duplex(
                        portconnectionspeed_elems[port_nr].text
                    )
                except (IndexError, AttributeError):
                    status_text = self.port_status.get(port_nr + 1, {}).get(
                        "status", None
                    )
                    modus_speed_text = self.port_status.get(port_nr + 1, {}).get(
                        "modus_speed", None
                    )
                    connection_speed_text = self.port_status.get(port_nr + 1, {}).get(
                        "connection_speed", None
                    )
                status_by_port[port_nr + 1] = {
                    "status": status_text,
                    "modus_speed": modus_speed_text,
                    "connection_speed": connection_speed_text,
                }

        self.port_status = status_by_port
        _LOGGER.debug("Port Status is %s", self.port_status)
        return status_by_port

    def parse_port_statistics(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from the html page."""
        if self.has_api_v2():
            return self.parse_port_statistics_v2(page, ports)
        return self.parse_port_statistics_v1(page, ports)

    def parse_port_statistics_v1(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from the html page."""
        tree = html.fromstring(page.content)
        rx_elems = tree.xpath('//tr[@class="portID"]/td[2]')
        tx_elems = tree.xpath('//tr[@class="portID"]/td[3]')
        crc_elems = tree.xpath('//tr[@class="portID"]/td[4]')

        # convert to int (base 10)
        rx = convert_to_int(rx_elems, output_elems=ports, base=10, attr_name="text")
        tx = convert_to_int(tx_elems, output_elems=ports, base=10, attr_name="text")
        crc = convert_to_int(crc_elems, output_elems=ports, base=10, attr_name="text")
        io_zeros = [0] * ports
        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": io_zeros,
        }

    def parse_port_statistics_v2(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from the html page."""
        tree = html.fromstring(page.content)
        rx_elems = tree.xpath('//input[@name="rxPkt"]')
        tx_elems = tree.xpath('//input[@name="txpkt"]')
        crc_elems = tree.xpath('//input[@name="crcPkt"]')

        # convert to int (base 16)
        rx = convert_to_int(rx_elems, output_elems=ports, base=16, attr_name="value")
        tx = convert_to_int(tx_elems, output_elems=ports, base=16, attr_name="value")
        crc = convert_to_int(crc_elems, output_elems=ports, base=16, attr_name="value")
        io_zeros = [0] * ports
        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": io_zeros,
        }

    def parse_poe_port_config(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse PoE port configuration from the html page."""
        raise NotImplementedError

    def parse_poe_port_status(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse PoE port status from the html page."""
        raise NotImplementedError

    def parse_error(self, page: Response | BaseResponse) -> str | None:
        """Parse error from the html page."""
        tree = html.fromstring(page.content)
        error_msg = tree.xpath('//input[@id="err_msg"]')
        if error_msg:
            return error_msg[0].value
        return None

    def parse_reboot_success(self, page: Response | BaseResponse) -> bool:
        """Parse if reboot was successful."""
        return page.status_code == requests.codes.ok

    def parse_vlan_status(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse VLAN status from the html page."""
        raise NotImplementedError

    def parse_form_data(self, page: Response | BaseResponse) -> dict[str, str]:
        """
        Return the fields the page's first form would submit in a browser.

        Disabled fields, unchecked checkboxes/radios and unnamed fields are
        left out. Fields enabled by JavaScript at page load are not known
        here and must be added by the caller.
        """
        if not page.content:
            return {}
        forms = html.fromstring(page.content).forms
        if not forms:
            return {}
        return {name: value for name, value in forms[0].form_values() if name}

    def parse_vlan_mode_enabled(self, page: Response | BaseResponse) -> bool:
        """Return True when the VLAN mode shown on this page is enabled."""
        raise NotImplementedError

    def parse_vlan_ids(self, page: Response | BaseResponse) -> list[int]:
        """Parse the configured VLAN IDs from the VLAN overview page."""
        raise NotImplementedError

    def parse_vlan_membership(self, page: Response | BaseResponse) -> dict[str, Any]:
        """
        Parse a single-VLAN membership page.

        Returns vlan_id (shown VLAN), hidden_mem (raw form value),
        hash (form hash) and cfg (port -> VLANMember).
        """
        raise NotImplementedError

    def parse_vlan_pvids(self, page: Response | BaseResponse) -> dict[int, int]:
        """Parse port -> PVID from the PVID page."""
        raise NotImplementedError

    def parse_port_settings(
        self, page: Response | BaseResponse
    ) -> dict[int, dict[str, Any]]:
        """Parse per-port settings (name/speed/rates/flow-control)."""
        raise NotImplementedError

    def parse_ip_config(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse current IP/DHCP configuration."""
        del page
        raise NotImplementedError


class GS105E(PageParser):
    """Parser for the GS105E switch."""

    def __init__(self) -> None:
        """Initialize the GS105E parser."""
        super().__init__()


class GS105Ev2(PageParser):
    """Parser for the GS105Ev2 switch."""

    def __init__(self) -> None:
        """Initialize the GS105Ev2 parser."""
        super().__init__()

    def parse_switch_metadata(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse switch info from the html page."""
        tree = html.fromstring(page.content)

        switch_name = get_first_value(tree, '//input[@id="switch_name"]')
        switch_serial_number = get_text_from_next_element(
            tree, '//td[contains(text(),"Serial Number")]'
        )

        # Detect Firmware
        self._switch_firmware = get_text_from_next_element(
            tree, '//td[contains(text(),"Firmware Version")]'
        )

        # Some units do not list the bootloader on the switch info page
        # (seen on a GS105PE updated to V1.6.0.17 through the TFTP loader).
        try:
            self._switch_bootloader = get_text_from_next_element(
                tree, '//td[contains(text(),"Bootloader Version")]'
            )
        except NetgearPlusPageParserError:
            self._switch_bootloader = "unknown"

        return {
            "switch_name": switch_name,
            "switch_serial_number": switch_serial_number,
            "switch_bootloader": self._switch_bootloader,
            "switch_firmware": self._switch_firmware,
        }

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status from the html page."""
        status_by_port = {}

        tree = html.fromstring(page.content)
        _port_elems = tree.xpath('//tr[@class="portID"]/td[3]')
        portstatus_elems = tree.xpath('//tr[@class="portID"]/td[4]')
        portspeed_elems = tree.xpath('//tr[@class="portID"]/td[5]')
        portconnectionspeed_elems = tree.xpath('//tr[@class="portID"]/td[6]')
        portflowcontrol_elems = tree.xpath('//tr[@class="portID"]/td[7]')

        for port_nr in range(ports):
            try:
                description_text = _port_elems[port_nr].text or ""
                status_text = portstatus_elems[port_nr].text.strip()
                modus_speed_text = portspeed_elems[port_nr].text.strip()
                connection_speed_text = strip_duplex(
                    portconnectionspeed_elems[port_nr].text
                )
                flow_control_text = portflowcontrol_elems[port_nr].text.strip()
            except (IndexError, AttributeError):
                description_text = self.port_status.get(port_nr + 1, {}).get(
                    "description", None
                )
                status_text = self.port_status.get(port_nr + 1, {}).get("status", None)
                modus_speed_text = self.port_status.get(port_nr + 1, {}).get(
                    "modus_speed", None
                )
                connection_speed_text = self.port_status.get(port_nr + 1, {}).get(
                    "connection_speed", None
                )
                flow_control_text = self.port_status.get(port_nr + 1, {}).get(
                    "flow_control", None
                )
            status_by_port[port_nr + 1] = {
                "description": description_text,
                "status": status_text,
                "modus_speed": modus_speed_text,
                "connection_speed": connection_speed_text,
                "flow_control": flow_control_text,
            }

        self.port_status = status_by_port
        _LOGGER.debug("Port Status is %s", self.port_status)
        return status_by_port

    def parse_port_statistics(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from the html page."""
        tree = html.fromstring(page.content)
        rx_turnover_elems = tree.xpath('//tr[@class="portID"]/input[1]')
        rx_current_elems = tree.xpath('//tr[@class="portID"]/input[2]')
        tx_turnover_elems = tree.xpath('//tr[@class="portID"]/input[3]')
        tx_current_elems = tree.xpath('//tr[@class="portID"]/input[4]')
        crc_turnover_elems = tree.xpath('//tr[@class="portID"]/input[5]')
        crc_current_elems = tree.xpath('//tr[@class="portID"]/input[6]')

        # calculate int bytes
        rx = [
            combine_32bit_words(turnover, current)
            for turnover, current in zip(
                convert_to_int(
                    rx_turnover_elems, output_elems=ports, base=10, attr_name="value"
                ),
                convert_to_int(
                    rx_current_elems, output_elems=ports, base=10, attr_name="value"
                ),
                strict=False,
            )
        ]
        tx = [
            combine_32bit_words(turnover, current)
            for turnover, current in zip(
                convert_to_int(
                    tx_turnover_elems, output_elems=ports, base=10, attr_name="value"
                ),
                convert_to_int(
                    tx_current_elems, output_elems=ports, base=10, attr_name="value"
                ),
                strict=True,
            )
        ]
        crc = [
            combine_32bit_words(turnover, current)
            for turnover, current in zip(
                convert_to_int(
                    crc_turnover_elems, output_elems=ports, base=10, attr_name="value"
                ),
                convert_to_int(
                    crc_current_elems, output_elems=ports, base=10, attr_name="value"
                ),
                strict=True,
            )
        ]
        io_zeros = [0] * ports
        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": io_zeros,
        }


class GS105PE(GS105Ev2):
    """Parser for the GS105PE switch."""

    def __init__(self) -> None:
        """Initialize the GS105PE parser."""
        super().__init__()


class GS108E(PageParser):
    """Parser for the GS108E switch."""

    def __init__(self) -> None:
        """Initialize the GS108E parser."""
        super().__init__()


class GS108Ev3(PageParser):
    """Parser for the GS108Ev3 switch."""

    # hiddenMem code -> membership on 8021qMembe.htm
    _VLAN_MEMBER_CODES: ClassVar[dict[str, VLANMember]] = {
        code: member for member, code in GS108Ev3Model.VLAN_MEMBER_CODES.items()
    }

    def __init__(self) -> None:
        """Initialize the GS108Ev3 parser."""
        super().__init__()

    def parse_vlan_mode_enabled(self, page: Response | BaseResponse) -> bool:
        """Return True when the 'Enable' radio of the status row is checked."""
        tree = html.fromstring(page.content)
        return bool(tree.xpath('//input[@name="status" and @value="Enable"]/@checked'))

    def parse_vlan_ids(self, page: Response | BaseResponse) -> list[int]:
        """Parse VLAN IDs from the vlanck<n> checkboxes on 8021qCf.htm."""
        tree = html.fromstring(page.content)
        return [
            int(value)
            for value in tree.xpath('//input[starts-with(@name, "vlanck")]/@value')
            if value.isdigit()
        ]

    def parse_vlan_membership(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse the VLAN currently shown on 8021qMembe.htm/.cgi."""
        tree = html.fromstring(page.content)
        selected = tree.xpath('//select[@id="vlanIdOption"]/option[@selected]/@value')
        hidden_mem = get_first_value(tree, '//input[@id="hiddenMem"]') or ""
        if not selected or not selected[0].isdigit():
            message = "No VLAN selected on membership page"
            raise NetgearPlusPageParserError(message)
        if not hidden_mem or any(c not in self._VLAN_MEMBER_CODES for c in hidden_mem):
            message = f"Unexpected VLAN membership value {hidden_mem!r}"
            raise NetgearPlusPageParserError(message)
        return {
            "vlan_id": int(selected[0]),
            "hidden_mem": hidden_mem,
            "hash": next(iter(tree.xpath('//input[@id="hash"]/@value')), None),
            "cfg": {
                port: self._VLAN_MEMBER_CODES[code]
                for port, code in enumerate(hidden_mem, 1)
            },
        }

    def parse_vlan_pvids(self, page: Response | BaseResponse) -> dict[int, int]:
        """Parse port -> PVID from portPVID.htm."""
        tree = html.fromstring(page.content)
        pvids = {}
        for row in tree.xpath('//tr[@class="portID"]'):
            cells = row.xpath("./td")
            port_text = cells[1].text_content().strip()
            pvid_text = cells[2].text_content().strip()
            if port_text.isdigit() and pvid_text.isdigit():
                pvids[int(port_text)] = int(pvid_text)
        return pvids

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status and add the flow control column of status.htm."""
        status_by_port = super().parse_port_status(page, ports)
        if not status_by_port:
            return status_by_port
        flow_elems = html.fromstring(page.content).xpath('//tr[@class="portID"]/td[6]')
        for port_nr, port_status in status_by_port.items():
            try:
                port_status["flow_control"] = flow_elems[port_nr - 1].text.strip()
            except (IndexError, AttributeError):
                port_status["flow_control"] = None
        return status_by_port

    def parse_ip_config(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse current IP/DHCP configuration from switch_info.htm."""
        tree = html.fromstring(page.content)

        def _val(name: str) -> str:
            values = tree.xpath(f'//input[@name="{name}"]/@value')
            return values[0].strip() if values else ""

        return {
            "dhcp": _val("dhcp_mode") == "1",
            "ip_address": _val("ip_address"),
            "subnet_mask": _val("subnet_mask"),
            "gateway": _val("gateway_address"),
        }


class GS108Ev4(PageParser):
    """Parser for the GS108Ev4 switch."""

    def __init__(self) -> None:
        """Initialize the GS108Ev4 parser."""
        super().__init__()

    def parse_switch_metadata(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse switch info from the html page."""
        tree = html.fromstring(page.content)

        titles = tree.xpath('//div[@class="hid_info_title"]/span/text()')
        values = tree.xpath(
            '//div[@class="hid_info_title"]/following-sibling::div[1]/span/text()'
        )
        data = dict(zip(titles, values, strict=False))

        switch_name = get_first_value(tree, '//input[@id="switchName"]')
        switch_serial_number = data["ml198"]
        self._switch_firmware = data["ml089"]
        # unable to find bootloader version
        self._switch_bootloader = "unknown"

        return {
            "switch_name": switch_name,
            "switch_serial_number": switch_serial_number,
            "switch_bootloader": self._switch_bootloader,
            "switch_firmware": self._switch_firmware,
        }

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status from the html page."""
        status_by_port = {}

        tree = html.fromstring(page.content)
        blocks = tree.xpath('//li[contains(@class, "list_item")]')

        for port_nr in range(ports):
            try:
                port = blocks[port_nr].xpath('.//input[@class="port"]/@value')[0]
                status_text = blocks[port_nr].xpath(
                    './/span[contains(@class, "padding_r_18")]/span/text()'
                )[0]
                speed = blocks[port_nr].xpath('.//input[@class="Speed"]/@value')[0]
                connection_speed_text = strip_duplex(
                    blocks[port_nr].xpath('.//input[@class="LinkedSpeed"]/@value')[0]
                )
                modus_speed_text = [
                    "0",
                    "Auto",
                    "Disable",
                    "3",
                    "10M full",
                    "5",
                    "100M full",
                ][int(speed)]
            except (IndexError, AttributeError):
                status_text = self.port_status.get(port_nr + 1, {}).get("status", None)
                modus_speed_text = self.port_status.get(port_nr + 1, {}).get(
                    "modus_speed", None
                )
                connection_speed_text = self.port_status.get(port_nr + 1, {}).get(
                    "connection_speed", None
                )
            status_by_port[int(port)] = {
                "status": status_text,
                "modus_speed": modus_speed_text,
                "connection_speed": connection_speed_text,
            }

        self.port_status = status_by_port
        return status_by_port

    def parse_port_statistics(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from the html page."""
        tree = html.fromstring(page.content)
        li_elements = tree.xpath("//li")
        rx = [0] * ports
        tx = [0] * ports
        crc = [0] * ports
        for li in li_elements:
            try:
                port_number = li.xpath(".//span[1]/text()")
                if not port_number:
                    continue
                port_number = int(port_number[0].strip())
            except ValueError:
                continue
            inputs = li.xpath("following-sibling::input[@type='hidden']/@value")
            rx[port_number - 1] = combine_32bit_words(int(inputs[0]), int(inputs[1]))
            tx[port_number - 1] = combine_32bit_words(int(inputs[2]), int(inputs[3]))
            crc[port_number - 1] = combine_32bit_words(int(inputs[4]), int(inputs[5]))
        io_zeros = [0] * ports
        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": io_zeros,
        }


class GS108PEv3(PageParser):
    """Parser for the GS108PEv3 switch."""

    def __init__(self) -> None:
        """Initialize the GS108PEv3 parser."""
        super().__init__()

    def parse_client_hash(self, page: Response | BaseResponse) -> str | None:
        """
        Parse the client hash from the html page.

        Some GS108PEv3 firmware builds (EN, #215) serve 'rand' instead of
        'hash' on this page; fall back to it when 'hash' is absent.
        """
        tree = html.fromstring(page.content)
        try:
            return get_first_value(tree, '//input[@name="hash"]')
        except NetgearPlusPageParserError:
            return get_first_value(tree, '//input[@name="rand"]')


class GS305E(GS105Ev2):
    """Parser for the GS305E switch."""

    def __init__(self) -> None:
        """Initialize the GS305E parser."""
        super().__init__()


class GS308E(PageParser):
    """Parser for the GS308E switch."""

    def __init__(self) -> None:
        """Initialize the GS308E parser."""
        super().__init__()


class GS308Ev4(GS108Ev4):
    """Parser for the GS308Ev4 switch."""

    def __init__(self) -> None:
        """Initialize the GS308Ev4 parser."""
        super().__init__()

    def parse_reboot_success(self, page: Response | BaseResponse) -> bool:
        """Parse if reboot was successful."""
        return page.status_code in [
            requests.codes.ok,
            requests.codes.no_response,
        ]


class EMxSeries(PageParser):
    """Parser for the GS110EMX switch."""

    def __init__(self) -> None:
        """Initialize the GS110EMX parser."""
        super().__init__()

    def parse_switch_metadata(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse switch info from the html page."""
        tree = html.fromstring(page.content)

        switch_name = get_first_value(tree, '//input[@name="switch_name"]')
        switch_serial_number = get_text_from_next_element(
            tree, '//td[contains(text(),"Serial Number")]'
        )
        self._switch_bootloader = "unknown"
        self._switch_firmware = get_text_from_next_element(
            tree, '//td[contains(text(),"Firmware Version")]'
        )

        return {
            "switch_name": switch_name,
            "switch_serial_number": switch_serial_number,
            "switch_bootloader": self._switch_bootloader,
            "switch_firmware": self._switch_firmware,
        }

    def parse_client_hash(self, page: Response | BaseResponse) -> str | None:
        """Return None as these switches do not have a hash value."""
        del page
        return None

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status from the html page."""
        tree = html.fromstring(page.content)

        xtree_port_statusses = tree.xpath('//tr[@class="portID"]')

        if len(xtree_port_statusses) != ports:
            message = f"Port count mismatch: {len(xtree_port_statusses)} != {ports}"
            raise NetgearPlusPageParserError(message)

        status_by_port = {}
        for element in xtree_port_statusses:
            try:
                port_nr = element.xpath('./td/input[@name="PORT_NO"]')[0].value
                port_nr = int(port_nr)
            except IndexError as error:
                message = "parse_port_status: Port number not found."
                raise NetgearPlusPageParserError(message) from error
            except ValueError as error:
                message = f"parse_port_status: Port number ({port_nr}) not an integer."
                raise NetgearPlusPageParserError(message) from error

            xtree_port_attributes = element.xpath("./td")
            description_text = (xtree_port_attributes[2].text or "").strip() or None
            port_state_text = xtree_port_attributes[3].text.strip()
            modus_speed_text = xtree_port_attributes[4].text.strip()
            connection_speed_text = strip_duplex(xtree_port_attributes[5].text)
            flow_control_text = (xtree_port_attributes[6].text or "").strip() or None

            status_by_port[port_nr] = {
                "description": description_text,
                "status": port_state_text,
                "modus_speed": modus_speed_text,
                "connection_speed": connection_speed_text,
                "flow_control": flow_control_text,
            }

        self.port_status = status_by_port
        _LOGGER.debug("Port Status is %s", self.port_status)
        return status_by_port

    def parse_port_statistics(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from the html page."""
        tree = html.fromstring(page.content)
        rx = []
        tx = []
        crc = []

        page_inputs = tree.xpath('//table/tr[@class="portID"]/td')

        for port_nr in range(ports):
            try:
                rx_value = int(page_inputs[port_nr * 4 + 1].text)
            except (IndexError, ValueError):
                rx_value = 0
            rx.append(rx_value)
            try:
                tx_value = int(page_inputs[port_nr * 4 + 2].text)
            except (IndexError, ValueError):
                tx_value = 0
            tx.append(tx_value)
            try:
                crc_value = int(page_inputs[port_nr * 4 + 3].text)
            except (IndexError, ValueError):
                crc_value = 0
            crc.append(crc_value)

        io_zeros = [0] * ports
        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": io_zeros,
        }


class GS110EMX(EMxSeries):
    """Parser for the GS110EMX switch."""

    def __init__(self) -> None:
        """Initialize the GS110EMX parser."""
        super().__init__()


class XS512EM(EMxSeries):
    """Parser for the GS110EMX switch."""

    def __init__(self) -> None:
        """Initialize the GS110EMX parser."""
        super().__init__()


class GS810EMX(EMxSeries):
    """Parser for the GS810EMX switch."""

    def __init__(self) -> None:
        """Initialize the GS810EMX parser."""
        super().__init__()

    def parse_port_statistics(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """
        Parse port statistics from the html page.

        The GS810EMX (Nighthawk SX10) gaming GUI renders this table
        without the 'portID' row class used by other EMx switches.
        """
        tree = html.fromstring(page.content)
        rx = []
        tx = []
        crc = []

        page_inputs = tree.xpath('//table[@id="tbl1"]/tr[not(@class)]/td')

        for port_nr in range(ports):
            try:
                rx_value = int(page_inputs[port_nr * 4 + 1].text)
            except (IndexError, ValueError):
                rx_value = 0
            rx.append(rx_value)
            try:
                tx_value = int(page_inputs[port_nr * 4 + 2].text)
            except (IndexError, ValueError):
                tx_value = 0
            tx.append(tx_value)
            try:
                crc_value = int(page_inputs[port_nr * 4 + 3].text)
            except (IndexError, ValueError):
                crc_value = 0
            crc.append(crc_value)

        io_zeros = [0] * ports
        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": io_zeros,
        }


class XS716E(PageParser):
    """Parser for the XS716E switch (system.htm / portconf.htm / statist.htm)."""

    def __init__(self) -> None:
        """Initialize the XS716E parser."""
        super().__init__()

    def parse_switch_metadata(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse switch info from system.htm."""
        tree = html.fromstring(page.content)

        def value_for(label_id: str) -> str:
            return get_first_text(
                tree,
                f'//span[@id="{label_id}"]/parent::td/following-sibling::td[1]',
            )

        self._switch_bootloader = "unknown"
        self._switch_firmware = value_for("system_fw_version")

        return {
            "switch_name": get_first_value(tree, '//input[@id="switch_name"]'),
            "switch_serial_number": value_for("system_serial_number"),
            "switch_bootloader": self._switch_bootloader,
            "switch_firmware": self._switch_firmware,
        }

    def parse_client_hash(self, page: Response | BaseResponse) -> str | None:
        """No per-request client hash on this model."""
        del page
        return None

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status from portconf.htm (table#tbl2, tr.portID rows)."""
        # Columns: [checkbox, port#, status, auto-neg, link speed, flow control,
        # max MTU]; port# / status / link speed also carry a hidden <input value>.
        tree = html.fromstring(page.content)
        rows = tree.xpath('//tr[@class="portID"]')
        if len(rows) != ports:
            message = f"Port count mismatch: {len(rows)} != {ports}"
            raise NetgearPlusPageParserError(message)

        def first(values: list[str]) -> str:
            return values[0].strip() if values else ""

        status_by_port = {}
        for row in rows:
            tds = row.xpath("./td")
            try:
                port_nr = int(first(tds[1].xpath(".//input/@value")))
            except (IndexError, ValueError) as error:
                message = "parse_port_status: port number not found."
                raise NetgearPlusPageParserError(message) from error
            status_by_port[port_nr] = {
                "status": first(tds[2].xpath(".//input/@value")),
                "modus_speed": first(tds[3].xpath(".//span/text()")),
                "connection_speed": strip_duplex(
                    first(tds[4].xpath(".//input/@value"))
                ),
                "flow_control": first(tds[5].xpath(".//span/text()")),
            }
        self._port_status = status_by_port
        _LOGGER.debug("Port Status is %s", status_by_port)
        return status_by_port

    def parse_port_statistics(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from statist.htm (table#tbl2, tr.portID rows)."""
        # Columns: [port#, bytes received, bytes sent, CRC errors].
        # Byte counters are 32-bit and wrap around.
        tree = html.fromstring(page.content)
        rows = tree.xpath('//tr[@class="portID"]')
        rx = [0] * ports
        tx = [0] * ports
        crc = [0] * ports

        def cell_int(cell: html.HtmlElement) -> int:
            try:
                return int(cell.text.strip())
            except (AttributeError, ValueError):
                return 0

        for row in rows:
            tds = row.xpath("./td")
            try:
                port_index = int(tds[0].text.strip()) - 1
            except (IndexError, AttributeError, ValueError):
                continue
            if not 0 <= port_index < ports:
                continue
            rx[port_index] = cell_int(tds[1])
            tx[port_index] = cell_int(tds[2])
            crc[port_index] = cell_int(tds[3])

        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": [0] * ports,
        }


class GS30xSeries(PageParser):
    """Parser for the GS30x switch series."""

    def __init__(self) -> None:
        """Initialize the GS30xSeries parser."""
        super().__init__()

    def parse_switch_metadata(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse switch info from the html page."""
        tree = html.fromstring(page.content)

        switch_name = get_first_text(tree, '//div[@id="switch_name"]')
        switch_serial_number = get_text_from_next_parent_element(
            tree, '//span[text()="ml198"]'
        )
        self._switch_bootloader = "unknown"
        self._switch_firmware = get_text_from_next_parent_element(
            tree, '//span[text()="ml089"]'
        )

        return {
            "switch_name": switch_name,
            "switch_serial_number": switch_serial_number,
            "switch_bootloader": self._switch_bootloader,
            "switch_firmware": self._switch_firmware,
        }

    def parse_led_status(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse status of the front panel LEDs from the html page."""
        tree = html.fromstring(page.content)
        led_status = get_first_text(tree, '//span[@id="led_switch"]')
        return {"led_status": "on" if led_status == "ON" else "off"}

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status from the html page."""
        tree = html.fromstring(page.content)

        status_by_port = {}
        for port0 in range(ports):
            port_nr = port0 + 1
            xtree_port = tree.xpath(f'//div[@name="isShowPot{port_nr}"]')[0]
            port_state_text = xtree_port[1][0].text

            modus_speed_text = tree.xpath('//input[@class="Speed"]')[port0].value
            if modus_speed_text == "1":
                modus_speed_text = "Auto"
            connection_speed_text = strip_duplex(
                tree.xpath('//input[@class="LinkedSpeed"]')[port0].value
            )

            status_by_port[port_nr] = {
                "status": port_state_text,
                "modus_speed": modus_speed_text,
                "connection_speed": connection_speed_text,
            }

        self.port_status = status_by_port
        _LOGGER.debug("Port Status is %s", self.port_status)
        return status_by_port

    def parse_port_statistics(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from the html page."""
        tree = html.fromstring(page.content)
        rx = []
        tx = []
        crc = []

        page_inputs = tree.xpath('//*[@id="settingsStatusContainer"]/div/ul/input')
        for port_nr in range(ports):
            input_1_text: str = page_inputs[port_nr * 6].value
            input_2_text: str = page_inputs[port_nr * 6 + 1].value
            rx_value = combine_32bit_words(int(input_1_text), int(input_2_text))
            rx.append(rx_value)

            input_3_text: str = page_inputs[port_nr * 6 + 2].value
            input_4_text: str = page_inputs[port_nr * 6 + 3].value
            tx_value = combine_32bit_words(int(input_3_text), int(input_4_text))
            tx.append(tx_value)

            input_5_text: str = page_inputs[port_nr * 6 + 4].value
            input_6_text: str = page_inputs[port_nr * 6 + 5].value
            crc_value = combine_32bit_words(int(input_5_text), int(input_6_text))
            crc.append(crc_value)
        io_zeros = [0] * ports
        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": io_zeros,
        }

    def parse_poe_port_config(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse PoE port configuration from the html page (web UI "PoE > Config")."""
        switch_data = {}
        tree = html.fromstring(page.content)
        for item in tree.xpath('//li[contains(@class,"poe_port_list_item")]'):
            port_nr = int(get_first_value(item, './/input[@class="port"]'))
            power_active = get_first_value(item, './/input[@class="hidPortPwr"]')
            switch_data[f"port_{port_nr}_poe_power_active"] = (
                "on" if power_active == "1" else "off"
            )
        return switch_data

    def parse_poe_port_settings(
        self, page: Response | BaseResponse
    ) -> dict[int, dict[str, str]]:
        """Parse the PoE settings of every port."""
        fields = {
            "pwr_mode": "pwrMode",
            "admin_mode": "hidPortPwr",
            "port_prio": "portPrio",
            "pwr_limit_type": "pwrLimitType",
            "pwr_limit": "pwrLimit",
            "detec_type": "detecType",
            "longer_detect": "longerDetect",
        }
        settings: dict[int, dict[str, str]] = {}
        tree = html.fromstring(page.content)
        for item in tree.xpath('//li[contains(@class,"poe_port_list_item")]'):
            values = {
                key: get_first_value(item, f'.//input[@class="{css}"]')
                for key, css in {"port": "port", **fields}.items()
            }
            missing = [key for key, value in values.items() if value is None]
            if missing:
                message = f"PoE settings without value: {', '.join(missing)}"
                raise NetgearPlusPageParserError(message)
            port_nr = int(values.pop("port"))
            settings[port_nr] = values
        return settings

    def parse_poe_port_status(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse PoE port status from the html page (web UI "PoE > Status")."""
        switch_data = {}
        tree = html.fromstring(page.content)
        for item in tree.xpath('//li[contains(@class,"poe_port_list_item")]'):
            port_nr = int(get_first_value(item, './/input[@class="port"]'))
            prefix = f"port_{port_nr}_poe"

            status = get_first_text(
                item, './/span[contains(@class,"poe-power-mode")]/span'
            )
            status = status.strip().lower().replace(" ", "_")
            switch_data[f"{prefix}_status"] = status
            switch_data[f"{prefix}_power_delivered"] = (
                "on" if status == "delivering_power" else "off"
            )
            switch_data[f"{prefix}_class"] = _parse_poe_class(
                get_first_text(item, './/span[contains(@class,"powClassShow")]')
            )

            labels = _labelled_values(item)
            switch_data[f"{prefix}_voltage"] = _to_int(labels.get("ml570"))
            switch_data[f"{prefix}_current"] = _to_int(labels.get("ml572"))
            switch_data[f"{prefix}_output_power"] = _to_float(labels.get("ml574"))
            switch_data[f"{prefix}_temperature"] = _to_int(labels.get("ml575"))
            switch_data[f"{prefix}_fault"] = labels.get("ml581", "")
        return switch_data

    def parse_error(self, page: Response | BaseResponse) -> str | None:
        """Parse error from the html page."""
        tree = html.fromstring(page.content)
        error_msg = tree.xpath('//div[@class="pwdErrStyle"]')
        if error_msg:
            return error_msg[0].text
        return None

    def parse_reboot_success(self, page: Response | BaseResponse) -> bool:
        """Parse if reboot was successful."""
        return page.status_code in [
            requests.codes.ok,
            requests.codes.no_response,
        ]

    def parse_vlan_status(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse vlan page into a configuration dict."""
        tree = html.fromstring(page.content)
        modes = [
            m.attrib
            for m in tree.xpath('//div[contains(@class,"vlan-left-view")]//button')
        ]
        mode_idx = int(tree.xpath('//input[contains(@id,"vlanMod")]')[0].value)
        sel_mode = next(m["name"] for m in modes if int(m["mod-num"]) == mode_idx)
        vlans = {}
        ports = {}

        if sel_mode == "adv8021Q":
            # Doesn't seem like there is a better xpath than relying
            # on index for GS308EP
            desc = tree.xpath(
                '(//div[contains(@class, "vlan-right-view")]'
                '//ul[contains(@class, "tab-init")])[1]//li'
            )
            for d in desc:
                r = d.xpath(".//span")
                vlans[int(r[0].text_content())] = {
                    "name": r[1].text,
                    "members": [int(x) for x in r[2].text.strip().split(" ")],
                    "cfg": {
                        i: VLANMember.from_web_code(x)
                        for i, x in enumerate(
                            d.xpath(".//input[@hidden-mem]")[0].value, 1
                        )
                    },
                }
            for itm in tree.xpath('//ul[contains(@class, "pvid-tab")]//li'):
                port = int(itm.xpath('.//span[contains(@class, "pot-num")]')[0].text)
                ports[port] = {
                    "name": itm.xpath('.//div[contains(@class, "pot-nam")]/span')[
                        0
                    ].text,
                    "pvid": int(
                        next(
                            x[:-1]
                            for x in itm.xpath(".//span[@pvid-str]")[0]
                            .text.strip()
                            .split(",")
                            if "*" in x
                        )
                    ),
                    "vlans": {
                        vkey: vval["cfg"][port]
                        for vkey, vval in vlans.items()
                        if vval["cfg"][port] != VLANMember.EXCLUDED
                    },
                }
        elif sel_mode != "noVlan":
            _LOGGER.warning("Mode description for %s not implemented", sel_mode)

        return {
            "mode": sel_mode,
            "vlans": vlans,
            "ports": ports,
        }

    def parse_port_settings(
        self, page: Response | BaseResponse
    ) -> dict[int, dict[str, Any]]:
        """Parse per-port settings from dashboard.cgi."""
        tree = html.fromstring(page.content)
        result: dict[int, dict[str, Any]] = {}
        for li in tree.xpath('//li[contains(@class, "index_li")]'):
            port_in = li.xpath('.//input[contains(@class, "port") and @value][1]')
            if not port_in:
                continue
            try:
                port = int(port_in[0].value)
            except (TypeError, ValueError):
                continue
            name_el = li.xpath('.//input[contains(@class, "portName")]')
            speed_el = li.xpath(
                './/input[contains(@class, "Speed") '
                'and not(contains(@class, "LinkedSpeed"))]'
            )
            ing_el = li.xpath('.//input[contains(@class, "ingressRate")]')
            egr_el = li.xpath('.//input[contains(@class, "egressRate")]')
            flow_el = li.xpath('.//input[contains(@class, "flowCtr")]')
            result[port] = {
                "name": name_el[0].value if name_el else "",
                "speed": int(speed_el[0].value) if speed_el else 1,
                "ingress_rate": int(ing_el[0].value) if ing_el else 1,
                "egress_rate": int(egr_el[0].value) if egr_el else 1,
                "flow_control": int(flow_el[0].value) if flow_el else 2,
            }
        return result

    def parse_ip_config(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse current IP/DHCP configuration from ip_dhcp.cgi."""
        tree = html.fromstring(page.content)

        def _val(xpath: str) -> str:
            elems = tree.xpath(xpath)
            return elems[0].value if elems and elems[0].value is not None else ""

        return {
            "dhcp": _val('//input[@id="dhcpModFlag"]').lower() == "true",
            "ip_address": _val('//input[@id="ipStr"]'),
            "subnet_mask": _val('//input[@id="netMaskStr"]'),
            "gateway": _val('//input[@id="gatewayStr"]'),
        }

    def parse_client_hash(self, page: Response | BaseResponse) -> str | None:
        """Parse the client hash, explaining the factory-default password case."""
        try:
            return super().parse_client_hash(page)
        except NetgearPlusPageParserError as error:
            message = (
                "No client hash on the switch page. A switch that still has its "
                "factory-default password only serves a redirect page: set a "
                "password in the switch web UI first."
            )
            raise NetgearPlusPageParserError(message) from error

    def parse_initial_password_hash(self, page: Response | BaseResponse) -> str | None:
        """Parse the hash served by the factory-state hash iframe."""
        tree = html.fromstring(page.content)
        return get_first_value(tree, '//input[@id="hashEle"]')


class GS305EP(GS30xSeries):
    """Parser for the GS305EP switch."""

    def __init__(self) -> None:
        """Initialize the GS305EP parser."""
        super().__init__()


class GS305EPP(GS30xSeries):
    """Parser for the GS305EP switch."""

    def __init__(self) -> None:
        """Initialize the GS305EP parser."""
        super().__init__()


class GS308EP(GS30xSeries):
    """Parser for the GS108EP switch."""

    def __init__(self) -> None:
        """Initialize the GS308EP parser."""
        super().__init__()


class GS308EPP(GS30xSeries):
    """Parser for the GS108EP switch."""

    def __init__(self) -> None:
        """Initialize the GS308EP parser."""
        super().__init__()


class GS108EPP(GS30xSeries):
    """Parser for the GS108EPP switch."""

    def __init__(self) -> None:
        """Initialize the GS108EPP parser."""
        super().__init__()


class GS108EP(GS30xSeries):
    """Parser for the GS108EP switch."""

    def __init__(self) -> None:
        """Initialize the GS108EP parser."""
        super().__init__()


class GS31xSeries(PageParser):
    """Parser for the GS31x switch series."""

    def __init__(self) -> None:
        """Initialize the GS31xSeries parser."""
        super().__init__()

    def parse_switch_metadata(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse switch info from the html page."""
        tree = html.fromstring(page.content)

        switch_name = get_first_value(tree, '//input[@name="switchName"]')
        switch_serial_number = get_text_from_next_element(
            tree, '//p[contains(text(),"Serial Number")]'
        )
        self._switch_bootloader = "unknown"
        self._switch_firmware = get_text_from_next_element(
            tree, '//p[contains(text(),"Firmware Version")]'
        )

        return {
            "switch_name": switch_name,
            "switch_serial_number": switch_serial_number,
            "switch_bootloader": self._switch_bootloader,
            "switch_firmware": self._switch_firmware,
        }

    def parse_client_hash(self, page: Response | BaseResponse) -> str | None:
        """Return None as these switches do not have a hash value."""
        del page
        return None

    def parse_led_status(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse status of the front panel LEDs from the html page."""
        tree = html.fromstring(page.content)
        xpath = tree.xpath('//input[@id="ledStatus"]')
        if xpath:
            led_status = xpath[0].checked
        return {"led_status": "on" if led_status else "off"}

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status from the html page."""
        tree = html.fromstring(page.content)
        xtree_port_statusses = tree.xpath('//span[contains(@class,"status-on-port")]')
        xtree_port_attributes = tree.xpath('//div[@class="port-status"]')
        if len(xtree_port_statusses) != ports or len(xtree_port_attributes) != ports:
            message = (
                "Port count mismatch: Expected %s, got %s (status) and %s (attributes)",
                ports,
                len(xtree_port_statusses),
                len(xtree_port_attributes),
            )
            raise NetgearPlusPageParserError(message)
        status_by_port = {}
        for port_nr0 in range(ports):
            port_nr = port_nr0 + 1
            port_state_text = xtree_port_statusses[port_nr0].text
            port_attributes = xtree_port_attributes[port_nr0].xpath("./div/div/p")
            modus_speed_text = port_attributes[1].text
            connection_speed_text = strip_duplex(port_attributes[3].text)

            status_by_port[port_nr] = {
                "status": port_state_text,
                "modus_speed": modus_speed_text,
                "connection_speed": connection_speed_text,
            }

        self.port_status = status_by_port
        _LOGGER.debug("Port Status is %s", self.port_status)
        return status_by_port

    def parse_port_statistics(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from the html page."""
        tree = html.fromstring(page.content)
        rx = []
        tx = []
        crc = []

        page_inputs = tree.xpath("//table/tr/td")

        for port_nr in range(1, ports + 1):
            try:
                rx_value = int(page_inputs[port_nr * 4 + 1].text)
            except (IndexError, ValueError):
                rx_value = 0
            rx.append(rx_value)
            try:
                tx_value = int(page_inputs[port_nr * 4 + 2].text)
            except (IndexError, ValueError):
                tx_value = 0
            tx.append(tx_value)
            try:
                crc_value = int(page_inputs[port_nr * 4 + 3].text)
            except (IndexError, ValueError):
                crc_value = 0
            crc.append(crc_value)

        io_zeros = [0] * ports
        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": io_zeros,
        }

    def parse_poe_port_config(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse PoE port configuration from the html page."""
        switch_data = {}
        tree = html.fromstring(page.content)
        poe_port_config = {}
        poe_port_admin_state_x = tree.xpath(
            '//div[@id="devicesContainer"]//div[contains(@class,"port-wrap")]//span[contains(@class,"admin-state")]'
        )
        for i, x in enumerate(poe_port_admin_state_x):
            poe_port_config[i + 1] = (
                "on" if x.text.lower() in POE_PORT_ENABLED_STATUS else "off"
            )

        for poe_port_nr, poe_power_config in poe_port_config.items():
            switch_data[f"port_{poe_port_nr}_poe_power_active"] = poe_power_config
        return switch_data

    def parse_poe_port_status(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse PoE port status from the html page."""
        switch_data = {}
        tree = html.fromstring(page.content)
        for port_nr, wrap in enumerate(
            tree.xpath('//div[contains(@class,"port-wrap")]'), 1
        ):
            prefix = f"port_{port_nr}_poe"
            power = _to_float(_poe_text(wrap, "p", "OutputPower-text"))
            switch_data[f"{prefix}_output_power"] = (
                0.0 if power == POE_OUTPUT_POWER_NO_READING else power
            )
            status = _poe_text(wrap, "span", "Status-text")
            if status is not None:
                status = status.lower().replace(" ", "_")
                switch_data[f"{prefix}_power_delivered"] = (
                    "on" if status == "delivering_power" else "off"
                )
            else:
                switch_data[f"{prefix}_power_delivered"] = None
            switch_data[f"{prefix}_status"] = status
            switch_data[f"{prefix}_voltage"] = _to_optional_float(
                _poe_text(wrap, "p", "OutputVoltage-text")
            )
            switch_data[f"{prefix}_current"] = _to_optional_float(
                _poe_text(wrap, "p", "OutputCurrent-text")
            )
            switch_data[f"{prefix}_temperature"] = _to_optional_float(
                _poe_text(wrap, "p", "Temperature-text")
            )
            switch_data[f"{prefix}_fault"] = _poe_text(wrap, "p", "Fault-Status-text")
        return switch_data


class GS316EP(GS31xSeries):
    """Parser for the GS316EP switch."""

    def __init__(self) -> None:
        """Initialize the GS316EP parser."""
        super().__init__()


class GS316EPP(GS31xSeries):
    """Parser for the GS316EPP switch."""

    def __init__(self) -> None:
        """Initialize the GS316EPP parser."""
        super().__init__()


class JGSxxxSeries(PageParser):
    """Parser for the JGSxxx switch models."""

    META_DATA_PARTS = 9
    META_DATA_NAME = 1
    META_DATA_SERIAL_NUMBER = 8
    META_DATA_FIRMWARE = 3

    def __init__(self) -> None:
        """Initialize the GS108E parser."""
        super().__init__()

    def parse_switch_metadata(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse switch info from the html page."""
        switch_metadata = []
        result = re.search("sysGeneInfor = '([^']+)';", page.content.decode("utf8"))
        if result:
            switch_metadata = result.group(1).split("?")
        if len(switch_metadata) != self.META_DATA_PARTS:
            message = (
                "Switch metadata contains"
                f" {len(switch_metadata)} elements instead of "
                f"{self.META_DATA_PARTS}: {switch_metadata}"
            )
            raise NetgearPlusPageParserError(message)

        switch_name = switch_metadata[self.META_DATA_NAME]
        switch_serial_number = switch_metadata[self.META_DATA_SERIAL_NUMBER]
        self._switch_bootloader = "unknown"
        self._switch_firmware = switch_metadata[self.META_DATA_FIRMWARE]

        return {
            "switch_name": switch_name,
            "switch_serial_number": switch_serial_number,
            "switch_bootloader": self._switch_bootloader,
            "switch_firmware": self._switch_firmware,
        }

    def parse_client_hash(self, page: Response | BaseResponse) -> str | None:
        """Parse the client hash from the html page."""
        result = re.search("secureRand = '([^']+)';", page.content.decode("utf8"))
        if result and len(result.groups()):
            return result.group(1)
        return None

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status from the html page."""
        result = re.findall(
            r"portConfigEntry\[([0-9]+)\] = '([^']+)';", page.content.decode("utf8")
        )
        if len(result) != ports:
            message = (
                "Port count mismatch: Expected %s, got %s",
                ports,
                len(result),
            )
            raise NetgearPlusPageParserError(message)

        status_by_port = {}
        for status in result:
            port_nr = int(status[0]) + 1
            fields = status[1].split("?")
            # The web UI shows (and submits) the description HTML-decoded
            description_text = html_entities.unescape(fields[1]).strip() or None
            port_state_text = fields[2]
            modus_speed_text = fields[3]
            connection_speed_text = strip_duplex(fields[4])

            status_by_port[port_nr] = {
                "description": description_text,
                "status": port_state_text,
                "modus_speed": modus_speed_text,
                "connection_speed": connection_speed_text,
            }

        return status_by_port

    def parse_port_statistics(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from the html page."""
        result = re.findall(
            r"StatisticsEntry\[([0-9]+)\] = '([^']+)';", page.content.decode("utf8")
        )
        if len(result) != ports:
            message = (
                "Port count mismatch: Expected %s, got %s",
                ports,
                len(result),
            )
            raise NetgearPlusPageParserError(message)

        rx = []
        tx = []
        crc = []

        for port_nr in range(ports):
            statistics_entry = result[port_nr][1].split("?")
            rx.append(int(statistics_entry[1]))
            tx.append(int(statistics_entry[2]))
            crc.append(int(statistics_entry[3]))

        io_zeros = [0] * ports
        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": io_zeros,
        }

    def parse_error(self, page: Response | BaseResponse) -> str | None:
        """Parse error from the html page."""
        tree = html.fromstring(page.content)
        error_msg = tree.xpath('//div[@class="pwdErrStyle"]')
        if error_msg:
            return error_msg[0].text
        return None

    # vlanType on the VLAN pages
    _VLAN_TYPES: ClassVar[dict[str, str]] = {
        "1": "bscPotBsd",
        "2": "advPotBsd",
        "3": "bsc8021Q",
        "4": "adv8021Q",
    }
    # LAG admin state, depending on the UI language
    _DISABLED_TEXTS: ClassVar[set[str]] = {"disable", "deaktiviert"}

    @staticmethod
    def _js_string(text: str, name: str) -> str | None:
        """Return the value of `var name = '...'` in the page."""
        match = re.search(rf"\b{name}\s*=\s*'([^']*)'", text)
        return match.group(1) if match else None

    def parse_vlan_page(self, page: Response | BaseResponse) -> dict[str, Any]:
        """
        Parse the 802.1Q VLAN variables of a dot1based_advanced_* page.

        Returns mode (None when the page has no vlanType), vlans,
        ports (pvid; 'all' is how the firmware writes PVID 4094),
        lags (member ports of enabled LAGs), igmp_vlan and secure_rand.
        """
        text = page.content.decode("utf-8", "replace")
        vlan_type = re.search(r"\bvlanType\s*=\s*(\d+)", text)
        mode = None
        if vlan_type:
            mode = self._VLAN_TYPES.get(vlan_type.group(1), "noVlan")

        vlans: dict[int, dict[str, Any]] = {}
        for entry in filter(None, (self._js_string(text, "vlanMem") or "").split(",")):
            vid, *members = entry.split("?")
            cfg = {
                port: VLANMember(m) if m else VLANMember.EXCLUDED
                for port, m in enumerate(members, 1)
            }
            vlans[int(vid)] = {
                "name": None,
                "members": [p for p, m in cfg.items() if m != VLANMember.EXCLUDED],
                "cfg": cfg,
            }

        pvid_text = self._js_string(text, "pvid") or self._js_string(text, "vlanGroup")
        ports: dict[int, dict[str, Any]] = {}
        for port, value in enumerate((pvid_text or "").split("?"), 1):
            if not value:
                continue
            ports[port] = {
                "name": None,
                "pvid": 4094 if value == "all" else int(value),
                "vlans": {
                    vid: vlan["cfg"][port]
                    for vid, vlan in vlans.items()
                    if vlan["cfg"].get(port, VLANMember.EXCLUDED) != VLANMember.EXCLUDED
                },
            }

        lags = []
        for entry in re.findall(r"lagMemEntry\[\d+\]\s*=\s*'([^']*)'", text):
            _, admin, members = [*entry.split("?"), "", ""][:3]
            if admin.lower() not in self._DISABLED_TEXTS and members:
                lags.append([int(p) for p in members.split(",") if p])

        # igmpConf: the 6th field is the VLAN used by IGMP snooping
        igmp_fields = [*(self._js_string(text, "igmpConf") or "").split("?"), *[""] * 6]
        igmp_vlan = int(igmp_fields[5]) if igmp_fields[5].isdigit() else None

        return {
            "mode": mode,
            "vlans": vlans,
            "ports": ports,
            "lags": lags,
            "igmp_vlan": igmp_vlan,
            "secure_rand": self._js_string(text, "secureRand"),
        }

    def parse_vlan_status(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse the advanced 802.1Q VLAN page into a configuration dict."""
        parsed = self.parse_vlan_page(page)
        if parsed["mode"] != "adv8021Q":
            if parsed["mode"] not in (None, "noVlan"):
                _LOGGER.warning(
                    "Mode description for %s not implemented", parsed["mode"]
                )
            return {"mode": parsed["mode"] or "noVlan", "vlans": {}, "ports": {}}
        return {
            "mode": parsed["mode"],
            "vlans": parsed["vlans"],
            "ports": parsed["ports"],
        }

    def parse_ip_config(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse IP/DHCP settings from sysGeneInfor (switch info page)."""
        info = self._js_string(page.content.decode("utf-8", "replace"), "sysGeneInfor")
        fields = (info or "").split("?")
        if len(fields) < self.META_DATA_PARTS:
            message = "sysGeneInfor not found or incomplete"
            raise NetgearPlusPageParserError(message)
        return {
            "dhcp": fields[4] == "Enable",
            "ip_address": fields[5],
            "subnet_mask": fields[6],
            "gateway": fields[7],
        }


class JGS516PE(JGSxxxSeries):
    """Parser for the JGS516EP switch."""

    def __init__(self) -> None:
        """Initialize the JGS516EP parser."""
        super().__init__()


class JGS524Ev2(JGSxxxSeries):
    """Parser for the JGS524Ev2 switch."""

    def __init__(self) -> None:
        """Initialize the JGS524Ev2 parser."""
        super().__init__()


class GS116Ev2(JGSxxxSeries):
    """Parser for the GS116Ev2 switch."""

    def __init__(self) -> None:
        """Initialize the GS116Ev2 parser."""
        super().__init__()


class MS108EUP(GS31xSeries):
    """
    Parser for the MS108EUP switch (Multi-Gig 8-Port PoE++ Ultra60).

    This switch uses a similar interface to the GS316 series with Gambit
    authentication. The HTML structure follows the same patterns as GS31xSeries.

    Note: The switch also has a unique port rate endpoint at
    /iss/specific/getPortRate.html that returns real-time Mbps data in a
    different format (comma-separated values per port, ports separated by #).
    This is not currently implemented but could be added for enhanced
    traffic monitoring.
    """

    def __init__(self) -> None:
        """Initialize the MS108EUP parser."""
        super().__init__()

    def parse_led_status(self, page: Response | BaseResponse) -> dict[str, Any]:
        """
        Parse status of the front panel LEDs from the html page.

        MS108EUP uses 'portLedStatus' checkbox instead of 'ledStatus'.
        The checkbox has 'checked' attribute when LEDs are on.
        """
        tree = html.fromstring(page.content)
        # MS108EUP uses portLedStatus checkbox - checked means LEDs are on
        xpath = tree.xpath('//input[@id="portLedStatus"]')
        if xpath:
            # Check if the checkbox has 'checked' attribute
            led_on = xpath[0].get("checked") is not None
            return {"led_status": "on" if led_on else "off"}
        # Fallback: try the GS316 style
        xpath = tree.xpath('//input[@id="ledStatus"]')
        if xpath:
            led_status = xpath[0].get("checked") is not None
            return {"led_status": "on" if led_status else "off"}
        return {"led_status": "unknown"}


class JGS524PE(JGSxxxSeries):
    """Parser for the JGS524PE switch."""

    def __init__(self) -> None:
        """Initialize the JGS524PE parser."""
        super().__init__()


class GSS108E(PageParser):
    """Parser for the GSS108E switch."""

    def __init__(self) -> None:
        """Initialize the GSS108E parser."""
        super().__init__()

    def parse_switch_metadata(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse switch info from the html page."""
        tree = html.fromstring(page.content)

        switch_name = get_first_value(tree, '//input[@id="switch_name"]')
        switch_serial_number = get_first_text(tree, '//table[@id="tbl2"]/tr[3]/td[2]')

        self._switch_firmware = get_first_text(tree, '//table[@id="tbl2"]/tr[5]/td[2]')

        self._switch_bootloader = "unknown"

        return {
            "switch_name": switch_name,
            "switch_serial_number": switch_serial_number,
            "switch_bootloader": self._switch_bootloader,
            "switch_firmware": self._switch_firmware,
        }

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status from the html page."""
        status_by_port = {}

        tree = html.fromstring(page.content)
        _port_elems = tree.xpath('//tr[@class="portID"]/td[3]')
        portstatus_elems = tree.xpath('//tr[@class="portID"]/td[4]')
        portspeed_elems = tree.xpath('//tr[@class="portID"]/td[5]')
        portconnectionspeed_elems = tree.xpath('//tr[@class="portID"]/td[6]')
        # Firmware Version V1.6.0.9
        # localisation mappings from javascript object "lang" in the page source
        # and developer console, e.g. lang["ss022"] = "Up"
        for port_nr in range(ports):
            # Port Status - column 4
            try:
                portstatus_text = portstatus_elems[port_nr].text.strip()
                match portstatus_text:
                    # Up
                    case "ss022":
                        status_text = "Up"
                    # Down
                    case "ss023":
                        status_text = "Down"
                    case _:
                        raise NetgearPlusPageParserError(
                            "unmapped localisation string: " + portstatus_text
                        )
            except (IndexError, AttributeError):
                status_text = ""
            # Speed - column 5
            try:
                portspeed_text = portspeed_elems[port_nr].text.strip()
                match portspeed_text:
                    # Auto
                    case "ss024":
                        modus_speed_text = "Auto"
                    # Disable
                    case "ss013":
                        modus_speed_text = "Disable"
                    case _:
                        modus_speed_text = portspeed_elems[port_nr].text.strip()
            except (IndexError, AttributeError):
                modus_speed_text = ""
            # Linked Speed - column 6
            try:
                portconnectionspeed_text = portconnectionspeed_elems[port_nr].text
                match portconnectionspeed_text.strip():
                    # No Speed
                    case "ss027":
                        connection_speed_text = "No Speed"
                    case _:
                        connection_speed_text = strip_duplex(
                            portconnectionspeed_text
                        ).strip()
            except (IndexError, AttributeError):
                connection_speed_text = ""
            status_by_port[port_nr + 1] = {
                "status": status_text,
                "modus_speed": modus_speed_text,
                "connection_speed": connection_speed_text,
            }
        self.port_status = status_by_port
        _LOGGER.debug("Port Status is %s", self.port_status)
        return status_by_port

    def parse_error(self, page: Response | BaseResponse) -> str | None:
        """Parse error from the html page."""
        tree = html.fromstring(page.content)
        error_msg = tree.xpath('//div[@id="pwdErr"]')
        if error_msg:
            return error_msg[0].text
        return None


class MS3xxSeries(PageParser):
    """Parser for MS3xx series switches (JSON REST API)."""

    def __init__(self) -> None:
        """Initialize the MS3xx series parser."""
        super().__init__()

    def parse_switch_metadata(self, page: Response | BaseResponse) -> dict[str, Any]:
        """Parse switch info from the JSON API response."""
        data = json.loads(page.content)
        system_info = data.get("systemInfo", {})
        self._switch_firmware = system_info.get("firmwareVersion", "")
        self._switch_bootloader = ""
        return {
            "switch_name": system_info.get("switchName", ""),
            "switch_serial_number": system_info.get("serialNumber", ""),
            "switch_bootloader": self._switch_bootloader,
            "switch_firmware": self._switch_firmware,
        }

    def parse_port_status(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[int, dict[str, Any]]:
        """Parse port status from the JSON API response."""
        del ports
        data = json.loads(page.content)
        status_by_port: dict[int, dict[str, Any]] = {}
        for port_conf in data.get("portConfs", []):
            port_no = int(port_conf["portNo"])
            link_speed = str(port_conf.get("linkSpeed", ""))
            # Strip duplex suffix (e.g. "100M_F" -> "100M")
            connection_speed = re.sub(r"_[FH]$", "", link_speed)
            is_connected = bool(link_speed) and link_speed.lower() not in (
                "down",
                "disabled",
            )
            status_by_port[port_no] = {
                "status": "Up" if is_connected else "Down",
                "modus_speed": str(port_conf.get("linkSpeedConf", "")),
                "connection_speed": connection_speed,
            }
        self.port_status = status_by_port
        return status_by_port

    def parse_port_statistics(
        self, page: Response | BaseResponse, ports: int
    ) -> dict[str, Any]:
        """Parse port statistics from the JSON API response."""
        data = json.loads(page.content)
        rx = []
        tx = []
        crc = []
        for port_stat in data.get("portStatistics", []):
            rx.append(int(port_stat.get("bytesRecv", 0)))
            tx.append(int(port_stat.get("bytesSend", 0)))
            crc.append(int(port_stat.get("crcPackets", 0)))
        # Pad to expected number of ports in case the API returns fewer
        # entries than the model's port count (e.g. ports not yet initialised).
        while len(rx) < ports:
            rx.append(0)
            tx.append(0)
            crc.append(0)
        # The JSON API only provides cumulative byte counts, not real-time
        # speed, so speed_io is always zero. The caller computes speed from
        # the delta between consecutive cumulative readings.
        io_zeros = [0] * ports
        return {
            "traffic_rx": rx,
            "traffic_tx": tx,
            "sum_rx": rx,
            "sum_tx": tx,
            "crc_errors": crc,
            "speed_io": io_zeros,
        }

    def parse_client_hash(self, page: Response | BaseResponse) -> str | None:
        """No client hash for JSON REST API switches."""
        del page
        return None

    def parse_error(self, page: Response | BaseResponse) -> str | None:
        """Parse error from the JSON API response."""
        try:
            data = json.loads(page.content)
            if data.get("errCode", 0) != 0:
                return data.get("message", "Unknown error")
        except (ValueError, AttributeError):
            pass
        return None

    def has_api_v2(self) -> bool:
        """JSON REST API switches do not use the v2 HTML API."""
        return False


class MS305E(MS3xxSeries):
    """Parser for the MS305E switch."""

    def __init__(self) -> None:
        """Initialize the MS305E parser."""
        super().__init__()


class MS308E(MS3xxSeries):
    """Parser for the MS308E switch."""

    def __init__(self) -> None:
        """Initialize the MS308E parser."""
        super().__init__()


PARSERS = get_all_child_classes_dict(PageParser)
