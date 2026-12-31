# Copyright 2026 Michiel Fokke and contributors.
# SPDX-License-Identifier: Apache-2.0.
"""Tests for VLAN, port switching and IP config on the JGS524Ev2."""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import patch

import pytest
import requests
from py_netgear_plus import (
    BaseResponse,
    InvalidAdvancedVLANActionError,
    NetgearSwitchConnector,
    PortNotVLANMemberError,
)
from py_netgear_plus.models import JGS524Ev2, VLANMember
from py_netgear_plus.parsers import create_page_parser

PORTS = 24
PAGES = Path(__file__).parent.parent / "pages" / "JGS524Ev2" / "0"
SECURE_RAND = "0badc0de"


class _FakeJGS524Ev2:
    """
    Simulate the 802.1Q pages of a JGS524Ev2 (factory defaults by default).

    The pages only carry the JavaScript variables the web UI renders from.
    ``vlans`` maps VLAN ID -> 24 letters (U, T or E), ``pvids`` port -> PVID,
    ``lags`` lists the member ports of enabled LAGs. POSTs change the state
    like the switch's forms do; ``ignore_writes`` accepts but drops them.
    """

    def __init__(
        self,
        vlans: dict[int, str] | None = None,
        pvids: dict[int, int] | None = None,
        lags: list[list[int]] | None = None,
        vlan_type: int = 4,
        *,
        ignore_writes: bool = False,
    ) -> None:
        self.vlans = vlans or {1: "U" * PORTS}
        self.pvids = pvids or {}
        self.lags = lags or []
        self.vlan_type = vlan_type
        self.ignore_writes = ignore_writes
        self.speeds = dict.fromkeys(range(1, PORTS + 1), "Auto")
        self.posts: list[tuple[str, dict]] = []

    def _vlan_mem(self) -> str:
        return ",".join(
            f"{vid}?" + "?".join("" if m == "E" else m for m in cfg)
            for vid, cfg in sorted(self.vlans.items())
        )

    def _pvid(self) -> str:
        return "?".join(
            "all" if (p := self.pvids.get(port, 1)) == 4094 else str(p)
            for port in range(1, PORTS + 1)
        )

    def _lag_entries(self) -> str:
        lines = [
            f"lagMemEntry[{i}]='{i + 1}?"
            + (
                f"Enable?{','.join(map(str, self.lags[i]))}'"
                if i < len(self.lags)
                else "Disable?'"
            )
            + ";"
            for i in range(8)
        ]
        return "\n".join(lines)

    def _page(self, page_name: str) -> str:
        common = f"var secureRand = '{SECURE_RAND}';var portNum = {PORTS};"
        if page_name == "dot1based_advanced_vlan_conf.htm":
            script = (
                f"{common}var vlanType = {self.vlan_type};"
                f"var vlanMem = '{self._vlan_mem()}';"
                f"var pvid = '{self._pvid()}';"
                "var igmpConf = 'Enable?0?0?0?4?1';"
            )
        elif page_name == "dot1based_advanced_vlan_membership.htm":
            script = (
                f"{common}var vlanMem = '{self._vlan_mem()}';"
                f"var pvid = '{self._pvid()}';\n{self._lag_entries()}"
            )
        elif page_name == "dot1based_advanced_pvid.htm":
            script = (
                f"{common}var vlanGroup = '{self._pvid()}';"
                f"var vlanMem = '{self._vlan_mem()}';\n{self._lag_entries()}"
            )
        elif page_name == "status_status.htm":
            page = (PAGES / page_name).read_text(encoding="utf-8")
            return re.sub(
                r"(portConfigEntry\[(\d+)\] = '[^?]*\?[^?]*\?[^?]*\?)[^?]*",
                lambda m: m.group(1) + self.speeds[int(m.group(2)) + 1],
                page,
            )
        else:
            return (PAGES / page_name).read_text(encoding="utf-8")
        return f"<html><head><script>{script}</script></head><body></body></html>"

    def _post_conf(self, data: dict) -> None:
        if data["changeType"] == "1":  # mode change erases the VLAN config
            self.vlan_type = 4 if data["aDot1VLAN"] == "Enable" else 0
            self.vlans, self.pvids = {1: "U" * PORTS}, {}
        elif data.get("addVid"):
            self.vlans[int(data["addVid"])] = "E" * PORTS
        else:
            del self.vlans[int(data["delVid"])]

    def _post(self, page_name: str, data: dict) -> None:
        self.posts.append((page_name, dict(data)))
        assert data["secureRand"] == SECURE_RAND
        assert list(data)[:2] == ["submitId", "secureRand"]
        assert list(data)[-1] == "submitEnd"
        if self.ignore_writes:
            return
        if page_name == "dot1based_advanced_vlan_conf.htm":
            self._post_conf(data)
        elif page_name == "dot1based_advanced_vlan_membership.htm":
            member, tag = int(data["member"]), int(data["tag"])
            self.vlans[int(data["vid"])] = "".join(
                ("T" if tag >> p & 1 else "U") if member >> p & 1 else "E"
                for p in range(1, PORTS + 1)
            )
        elif page_name == "dot1based_advanced_pvid.htm":
            self.pvids[int(data["port"])] = int(data["pvid"])
        else:
            assert page_name == "status_status.htm"
            assert data["flow"] == "255"
            speed = {"0": "Deaktiviert", "1": "Auto"}[data["speed"]]
            self.speeds[int(data["port"])] = speed

    def fetch_page(
        self,
        method: str,
        url: str,
        data: dict,
        headers: dict | None = None,
    ) -> BaseResponse:
        del headers
        page_name = url.rsplit("/", 1)[-1]
        if method == "post":
            self._post(page_name, data)
        response = BaseResponse()
        response.status_code = requests.codes.ok
        response.content = self._page(page_name).encode("utf-8")
        return response

    def connector(self) -> NetgearSwitchConnector:
        connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
        connector._set_instance_attributes_by_model(JGS524Ev2())
        connector._page_parser = create_page_parser("JGS524Ev2")
        connector.fetch_page = self.fetch_page  # type: ignore[method-assign]
        connector._page_fetcher.request = (  # type: ignore[method-assign]
            lambda method, url, data, **_: self.fetch_page(method, url, data)
        )
        connector._client_hash = SECURE_RAND  # parsed from secureRand on login
        connector.VLAN_MODE_SETTLE_SECONDS = 0
        return connector


def test_vlan_status_default() -> None:
    """Factory default: VLAN 1 untagged on all ports, PVID 1."""
    result = _FakeJGS524Ev2().connector().vlan_status()

    assert result["mode"] == "adv8021Q"
    assert list(result["vlans"]) == [1]
    assert result["vlans"][1]["members"] == list(range(1, PORTS + 1))
    assert result["ports"][24] == {
        "name": None,
        "pvid": 1,
        "vlans": {1: VLANMember.UNTAGGED},
    }


def test_vlan_status_multiple_vlans() -> None:
    """Members are read from vlanMem, 'all' is the firmware's PVID 4094."""
    switch = _FakeJGS524Ev2(
        vlans={1: "U" * 23 + "E", 10: "T" + "E" * 22 + "U", 4094: "E" * 23 + "T"},
        pvids={24: 10, 23: 4094},
    )
    result = switch.connector().vlan_status()

    assert list(result["vlans"]) == [1, 10, 4094]
    assert result["vlans"][10]["members"] == [1, 24]
    assert result["vlans"][10]["cfg"][1] == VLANMember.TAGGED
    assert result["vlans"][10]["cfg"][24] == VLANMember.UNTAGGED
    assert result["ports"][24]["pvid"] == 10
    assert result["ports"][24]["vlans"] == {
        10: VLANMember.UNTAGGED,
        4094: VLANMember.TAGGED,
    }
    assert result["ports"][23]["pvid"] == 4094


@pytest.mark.parametrize("vlan_type", [0, 1, 2])
def test_vlan_status_other_modes(vlan_type: int) -> None:
    """Without advanced 802.1Q no VLANs are reported."""
    result = _FakeJGS524Ev2(vlan_type=vlan_type).connector().vlan_status()

    assert result["mode"] != "adv8021Q"
    assert result["vlans"] == {}
    assert result["ports"] == {}


def test_add_edit_remove_vlan() -> None:
    """Add a VLAN with members, change them and delete the VLAN again."""
    switch = _FakeJGS524Ev2()
    connector = switch.connector()
    ports = "E" * 20 + "TUEE"

    assert connector.add_vlan(10, ports_config=ports) is True
    assert switch.vlans[10] == ports
    assert switch.posts[0][1] == {
        "submitId": "vlanDot1VidCfg",
        "secureRand": SECURE_RAND,
        "changeType": "0",
        "confirmOK": "0",
        "addVid": "10",
        "submitEnd": "",
    }
    # port 21 tagged, port 22 untagged: bits 1 << 21 and 1 << 22
    assert switch.posts[1][1]["member"] == str((1 << 21) + (1 << 22))
    assert switch.posts[1][1]["tag"] == str(1 << 21)

    assert connector.edit_vlan(10, ports_config="E" * 22 + "TT") is True
    assert switch.vlans[10] == "E" * 22 + "TT"

    assert connector.remove_vlan(10) is True
    assert list(switch.vlans) == [1]
    assert switch.posts[-1][1]["delVid"] == "10"


def test_add_existing_vlan_is_refused() -> None:
    """An existing VLAN is not added again."""
    switch = _FakeJGS524Ev2(vlans={1: "U" * PORTS, 10: "E" * PORTS})
    assert switch.connector().add_vlan(10) is False
    assert switch.posts == []


def test_unchanged_membership_is_not_posted() -> None:
    """An edit without changes sends nothing."""
    switch = _FakeJGS524Ev2()
    assert switch.connector().edit_vlan(1, ports_config="U" * PORTS) is True
    assert switch.posts == []


def test_write_not_applied_returns_false() -> None:
    """A write the switch does not apply is reported."""
    switch = _FakeJGS524Ev2(ignore_writes=True)
    assert switch.connector().add_vlan(10) is False


@pytest.mark.parametrize(
    ("vlans", "pvids", "vlan_id"),
    [
        ({1: "U" * PORTS}, {}, 1),  # VLAN 1 cannot be deleted
        ({1: "U" * PORTS, 10: "U" * PORTS}, {5: 10}, 10),  # PVID of port 5
    ],
)
def test_remove_vlan_refused(
    vlans: dict[int, str], pvids: dict[int, int], vlan_id: int
) -> None:
    """Deletes the web UI refuses are refused before sending."""
    switch = _FakeJGS524Ev2(vlans=vlans, pvids=pvids)
    with pytest.raises(InvalidAdvancedVLANActionError):
        switch.connector().remove_vlan(vlan_id)
    assert switch.posts == []


def test_exclude_port_from_its_pvid_vlan_refused() -> None:
    """A port cannot leave the VLAN that is its PVID."""
    switch = _FakeJGS524Ev2()
    with pytest.raises(InvalidAdvancedVLANActionError):
        switch.connector().edit_vlan(1, ports_config="E" + "U" * 23)
    assert switch.posts == []


def test_lag_members_must_match() -> None:
    """All ports of a LAG need the same membership."""
    switch = _FakeJGS524Ev2(vlans={1: "U" * PORTS, 10: "E" * PORTS}, lags=[[3, 4]])
    with pytest.raises(InvalidAdvancedVLANActionError):
        switch.connector().edit_vlan(10, ports_config="EET" + "E" * 21)
    assert switch.posts == []


def test_vlan_writes_need_advanced_8021q() -> None:
    """VLAN writes require advanced 802.1Q mode."""
    switch = _FakeJGS524Ev2(vlan_type=1)
    with pytest.raises(InvalidAdvancedVLANActionError):
        switch.connector().add_vlan(10)


def test_set_vlan_pvid() -> None:
    """Set the PVID of one port; only member ports are allowed."""
    switch = _FakeJGS524Ev2(vlans={1: "U" * PORTS, 10: "E" * 23 + "U"})
    connector = switch.connector()

    assert connector.set_vlan_pvid(24, 10) is True
    assert switch.pvids == {24: 10}
    assert switch.posts[0] == (
        "dot1based_advanced_pvid.htm",
        {
            "submitId": "vlanDot1PvidCfg",
            "secureRand": SECURE_RAND,
            "port": "24",
            "pvid": "10",
            "submitEnd": "",
        },
    )
    with pytest.raises(PortNotVLANMemberError):
        connector.set_vlan_pvid(23, 10)


def test_set_vlan_mode() -> None:
    """Disabling erases the VLANs; enabling again starts from the defaults."""
    switch = _FakeJGS524Ev2(vlans={1: "U" * PORTS, 10: "E" * PORTS})
    connector = switch.connector()

    assert connector.set_vlan_mode("adv8021Q") is True
    assert switch.posts == []
    assert connector.set_vlan_mode("noVlan") is True
    assert switch.posts[0][1]["aDot1VLAN"] == "Disable"
    assert switch.posts[0][1]["changeType"] == "1"
    assert connector.set_vlan_mode("adv8021Q") is True
    assert list(switch.vlans) == [1]


@pytest.mark.parametrize(("state", "speed"), [("off", "0"), ("on", "1")])
def test_switch_port(state: str, speed: str) -> None:
    """The port's description is kept; success is read back from the status."""
    switch = _FakeJGS524Ev2()
    if state == "on":
        switch.speeds[2] = "Deaktiviert"
    connector = switch.connector()

    with patch.object(
        connector,
        "get_switch_infos",
        return_value={"port_2_description": "Test", "port_2_flow_control": "Aus"},
    ):
        assert connector.switch_port(2, state) is True

    assert switch.posts == [
        (
            "status_status.htm",
            {
                "submitId": "sysStatus",
                "secureRand": SECURE_RAND,
                "speed": speed,
                "flow": "255",
                "description": "Test",
                "port": "2",
                "submitEnd": "",
            },
        )
    ]


def test_switch_port_not_applied() -> None:
    """A port switch the status does not show is reported."""
    switch = _FakeJGS524Ev2(ignore_writes=True)
    connector = switch.connector()
    with patch.object(connector, "get_switch_infos", return_value={}):
        assert connector.turn_off_port(2) is False


def test_get_ip_config() -> None:
    """IP settings are read from sysGeneInfor."""
    assert _FakeJGS524Ev2().connector().get_ip_config() == {
        "dhcp": True,
        "ip_address": "192.168.0.1",
        "subnet_mask": "255.255.255.0",
        "gateway": "192.168.0.254",
    }


def test_capabilities() -> None:
    """VLAN read/write, port switching and read-only IP config."""
    model = JGS524Ev2()
    assert model.has_vlan_support()
    assert model.has_vlan_status()
    assert model.has_ip_config_status()
    assert not model.has_ip_config()  # read only
    assert model.SWITCH_PORT_TEMPLATES


def test_port_description_is_html_decoded() -> None:
    """The firmware escapes '(' and ')' in descriptions as &#40; and &#41;."""
    switch = _FakeJGS524Ev2()
    connector = switch.connector()
    page = switch.fetch_page("get", "http://192.168.0.1/config/status_status.htm", {})
    page.content = re.sub(
        rb"portConfigEntry\[0\] = '1\?[^?]*",
        b"portConfigEntry[0] = '1?Desk &#40;left&#41; &amp; more",
        page.content,
    )
    status = connector._page_parser.parse_port_status(page, PORTS)
    assert status[1]["description"] == "Desk (left) & more"
