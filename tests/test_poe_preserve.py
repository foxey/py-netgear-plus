# Copyright 2026 Michiel Fokke and contributors.
# SPDX-License-Identifier: Apache-2.0.
"""Tests for keeping PoE settings on PoE on/off."""

from pathlib import Path
from unittest.mock import patch

import pytest
from py_netgear_plus import NetgearSwitchConnector, models
from py_netgear_plus.fetcher import BaseResponse, PageNotLoadedError
from py_netgear_plus.parsers import (
    GS30xSeries,
    NetgearPlusPageParserError,
    create_page_parser,
)

SETTING_KEYS = {
    "pwr_mode",
    "admin_mode",
    "port_prio",
    "pwr_limit_type",
    "pwr_limit",
    "detec_type",
    "longer_detect",
}


def _page(model: str, seq: int = 0) -> BaseResponse:
    """Return the PoEPortConfig page of a fixture."""
    response = BaseResponse()
    response.status_code = 200
    response.content = Path(f"pages/{model}/{seq}/PoEPortConfig.cgi").read_bytes()
    return response


@pytest.mark.parametrize("model", ["GS308EP", "GS308EPP", "GS108EPP"])
def test_parse_poe_port_settings(model: str) -> None:
    """Parse PoE settings of all ports."""
    settings = GS30xSeries().parse_poe_port_settings(_page(model))
    assert sorted(settings) == list(range(1, 9))
    for port_settings in settings.values():
        assert set(port_settings) == SETTING_KEYS


@pytest.mark.parametrize(
    "model_cls", [models.GS308EP, models.GS308EPP, models.GS108EPP, models.GS108EP]
)
def test_preserve_flag(model_cls: type[models.AutodetectedSwitchModel]) -> None:
    """Model keeps PoE settings."""
    assert model_cls.PRESERVE_POE_SETTINGS is True


@pytest.mark.parametrize(
    ("model_cls", "fixture"),
    [
        (models.GS308EP, "GS308EP"),
        (models.GS308EPP, "GS308EPP"),
        (models.GS108EPP, "GS108EPP"),
    ],
)
@pytest.mark.parametrize("state", ["on", "off"])
def test_poe_data_keeps_settings(
    model_cls: type[models.GS30xSeries], fixture: str, state: str
) -> None:
    """Only ADMIN_MODE changes."""
    settings = GS30xSeries().parse_poe_port_settings(_page(fixture))
    for port, current in settings.items():
        data = model_cls().get_switch_poe_port_data(port, state, current=current)
        assert data["portID"] == port - 1
        assert data["ADMIN_MODE"] == (1 if state == "on" else 0)
        assert data["PORT_PRIO"] == current["port_prio"]
        assert data["POW_MOD"] == current["pwr_mode"]
        assert data["POW_LIMT_TYP"] == current["pwr_limit_type"]
        assert data["DETEC_TYP"] == current["detec_type"]
        assert data["DISCONNECT_TYP"] == current["longer_detect"]
        if current["pwr_limit_type"] == "2":
            assert data["POW_LIMT"] == current["pwr_limit"]
        else:
            assert "POW_LIMT" not in data


def test_gs308ep_fixture_has_non_default_ports() -> None:
    """GS308EP fixture differs from the old defaults."""
    settings = GS30xSeries().parse_poe_port_settings(_page("GS308EP"))
    old_defaults = {"pwr_mode": "3", "pwr_limit_type": "0", "detec_type": "2"}
    assert any(
        any(s[k] != v for k, v in old_defaults.items()) for s in settings.values()
    )


def test_without_current_falls_back_to_defaults() -> None:
    """Defaults without current settings."""
    data = models.GS308EP().get_switch_poe_port_data(3, "off")
    assert data["POW_MOD"] == 3
    assert data["POW_LIMT_TYP"] == 0
    assert "POW_LIMT" not in data


def test_poe_data_literal_values_gs308ep() -> None:
    """Form data for GS308EP fixture ports."""
    settings = GS30xSeries().parse_poe_port_settings(_page("GS308EP"))
    port1 = models.GS308EP().get_switch_poe_port_data(1, "off", current=settings[1])
    assert port1 == {
        "ACTION": "Apply",
        "portID": 0,
        "ADMIN_MODE": 0,
        "PORT_PRIO": "0",
        "POW_MOD": "3",
        "POW_LIMT_TYP": "2",
        "POW_LIMT": "30.0",
        "DETEC_TYP": "2",
        "DISCONNECT_TYP": "2",
    }
    port7 = models.GS308EP().get_switch_poe_port_data(7, "on", current=settings[7])
    assert port7 == {
        "ACTION": "Apply",
        "portID": 6,
        "ADMIN_MODE": 1,
        "PORT_PRIO": "0",
        "POW_MOD": "0",
        "POW_LIMT_TYP": "0",
        "DETEC_TYP": "0",
        "DISCONNECT_TYP": "0",
    }


def test_parse_poe_port_settings_rejects_missing_value() -> None:
    """Missing value raises."""
    page = _page("GS308EP")
    page.content = page.content.replace(
        b'class="pwrLimit" value=', b'class="pwrLimit" x=', 1
    )
    with pytest.raises(NetgearPlusPageParserError):
        GS30xSeries().parse_poe_port_settings(page)


def _connector(model: type[models.AutodetectedSwitchModel]) -> NetgearSwitchConnector:
    """Return an offline connector for a model."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.turn_on_offline_mode(f"pages/{model.MODEL_NAME}/0")
    connector._set_instance_attributes_by_model(model)
    connector._page_parser = create_page_parser(model.MODEL_NAME)
    return connector


def test_read_back_replaces_stale_hash() -> None:
    """Fresh hash replaces a stale one."""
    connector = _connector(models.GS308EP)
    connector._client_hash = "stale"
    connector._get_current_poe_port_settings(1)
    assert connector._client_hash not in (None, "stale")


def test_failed_read_back_does_not_write() -> None:
    """No write when settings can't be read."""
    connector = _connector(models.GS308EP)
    with (
        patch.object(
            NetgearSwitchConnector,
            "_get_current_poe_port_settings",
            side_effect=PageNotLoadedError("timeout"),
        ),
        patch.object(connector._page_fetcher, "request") as mock_request,
    ):
        assert connector.turn_off_poe_port(1) is False
        mock_request.assert_not_called()
