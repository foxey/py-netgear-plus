# Copyright 2026 Michiel Fokke and contributors.
# SPDX-License-Identifier: Apache-2.0.
"""Unit tests for the py_netgear_plus __init__ module."""

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock, patch

import pytest
import requests
import requests.cookies
from py_netgear_plus import (
    DEFAULT_PAGE,
    PORT_SPEED_DISABLED,
    NetgearSwitchConnector,
    _from_bytes_to_megabytes,
)
from py_netgear_plus.fetcher import (
    URL_REQUEST_TIMEOUT,
    BaseResponse,
    NotLoggedInError,
)
from py_netgear_plus.models import (
    GS105PE,
    GS108EP,
    GS108EPP,
    GS110EMX,
    GS305E,
    GS308E,
    GS308EP,
    GS308EPP,
    GS316EPP,
    GS810EMX,
    GSS108E,
    JGS516PE,
    JGS524PE,
    MS108EUP,
    MS305E,
    MS308E,
    XS512EM,
    XS716E,
    AutodetectedSwitchModel,
    GS105Ev2,
    GS108Ev3,
    GS108Ev4,
    GS108PEv3,
    GS308Ev4,
    JGS524Ev2,
    VLANMember,
)
from py_netgear_plus.netgear_crypt import hex_hmac_md5, merge_hash
from py_netgear_plus.parsers import NetgearPlusPageParserError, create_page_parser

if TYPE_CHECKING:
    from http.cookiejar import Cookie

# List of models with saved pages, extracted rand values and crypted passwords
MODEL_PARAMETERS = [
    (GS105Ev2, "897006492", "6e5b60b4082b2ac23103ec2e7caf0284", "<html></html>"),
    (GS105PE, "1578591883", "99915f464feee3be4193edd6dcc6b9b3", "<html></html>"),
    (GS108Ev3, "1763184457", "c2c905d5d99f592106a378bf709b737a", "<html></html>"),
    (GS108PEv3, "1735414426", "2038fc386c5e77ded19b31d7aa14a443", "<html></html>"),
    (
        GS110EMX,
        "2055460636",
        "3e51baecfd84e4c0010662d6d92a1253",
        '<html><input name="Gambit" value="cookie_value"></html>',
    ),
    (GS108Ev4, "1798387901", "0b9b21bb5c28b73e300cfb526d468bd9", "<html></html>"),
    (GS305E, "1018767543", "c01909066125ac45d275af0a6cd09b5e", "<html></html>"),
    (GS308E, "2102219470", "e8e0a9820f683fe8e64da0014a49902c", "<html></html>"),
    (GS308EP, "990464497", "43001294a37a3f2e1f919b64072a1a32", "<html></html>"),
    (GS308EPP, "1425622205", "e65ad5ee60718843afafeaa03bd1ec49", "<html></html>"),
    (GS108EPP, "1234567890", "9634b7001ec3022acb7ab8ff97ec7723", "<html></html>"),
    (
        GS316EPP,
        "1127757600",
        "3c630eb52109743e94ef671e137b3de0",
        '<html><input name="Gambit" value="cookie_value"></html>',
    ),
    (
        GS308Ev4,
        "1467252539",
        "5f01444681a83b9a39c6e9e1ea2a91db",
        "<html></html>",
    ),
    (
        JGS516PE,
        None,
        "26fe7cce1e480dd05e7f76155579d3ed",
        "<html></html>",
    ),
    (
        JGS524Ev2,
        None,
        "26fe7cce1e480dd05e7f76155579d3ed",
        "<html></html>",
    ),
    (
        JGS524PE,
        None,
        "26fe7cce1e480dd05e7f76155579d3ed",
        "<html></html>",
    ),
    (
        XS512EM,
        "1113244551",
        "6ca0965e7a44ee17eec5d575c8c56dd8",
        '<html><input name="Gambit" value="cookie_value"></html>',
    ),
    (
        GS810EMX,
        "1599815442",
        "31530bbaa7be64c61f98017f7a112b6e",
        '<html><input name="Gambit" value="cookie_value"></html>',
    ),
    (GSS108E, "2082437949", "1c0714cfd1c8595db5ba36ceae43b134", "<html></html>"),
    # XS716E has no rand value; crypted password = hex_hmac_md5("Password1").
    (XS716E, None, "26fe7cce1e480dd05e7f76155579d3ed", "<html></html>"),
    (
        MS108EUP,
        "514134199",
        "f28f4fc0b150997b3276763a33e0d058",
        '<html><input name="Gambit" value="cookie_value"></html>',
    ),
]
# Add models without a full set of pages with pytest.param(GSXYZ,
#   marks=pytest.mark.xfail(reason="no valid data pages"))
MODELS_FOR_GET_SWITCH_INFOS = [
    GS105Ev2,
    GS105PE,
    GS108Ev3,
    GS108PEv3,
    GS108Ev4,
    GS110EMX,
    GS305E,
    GS308E,
    GS308EP,
    GS308EPP,
    GS108EPP,
    GS308Ev4,
    GS316EPP,
    JGS516PE,
    JGS524Ev2,
    JGS524PE,
    XS512EM,
    GS810EMX,
    XS716E,
    GSS108E,
    MS108EUP,
]

# List of models for reboot test, with
# reboot response code and if page content is returned
MODELS_FOR_REBOOT = [
    (GS105Ev2, 200, True),
    (GS108Ev3, 200, True),
    (GS308Ev4, 444, False),
    (GS308EP, 444, False),
    (GS308EPP, 444, False),
    (GS108EPP, 444, False),
]

TEST_MODELS = [model[0] for model in MODEL_PARAMETERS]
# Models that confirm a port switch by reading the port status back are
# covered by their own tests below.
PORT_SWITCH_MODELS = [
    switch_model
    for switch_model in TEST_MODELS
    if switch_model.SWITCH_PORT_TEMPLATES
    and not switch_model.SWITCH_PORT_VERIFY_BY_STATUS
]
# The "Please wait..." pending-apply page carries a new form hash, so it only
# applies to models that authenticate port switching with a hash (not Gambit).
PORT_SWITCH_HASH_MODELS = [
    switch_model
    for switch_model in PORT_SWITCH_MODELS
    if "hash" in switch_model.SWITCH_PORT_TEMPLATES[0].get("params", {})
]


def _expected_template_params(
    template: dict, connector: NetgearSwitchConnector
) -> dict:
    """Return the auth/template params (hash, Gambit, literals) a request adds."""
    params = {}
    for key, value in template.get("params", {}).items():
        if value.startswith("literal:"):
            params[key] = value[8:]
        else:
            params[key] = getattr(connector, value)
    return params


def _add_template_params(
    connector: NetgearSwitchConnector, template: dict, data: dict
) -> None:
    """Add the template's session params (hash/Gambit) to expected form data."""
    for key, attr in template.get("params", {}).items():
        data[key] = getattr(connector, attr)


class PyTestPageFetcher:
    """A class to fetch pages from a file."""

    def __init__(self, switch_model: type[AutodetectedSwitchModel]) -> None:
        """Initialize the PageFetcher."""
        self.switch_model = switch_model
        self._sequence = 0

    def next_sequence(self) -> int:
        """Get the next sequence number."""
        self._sequence += 1
        return self._sequence

    def from_file(
        self,
        templates: list[dict[str, str]],
        client_hash: str = "",
    ) -> requests.Response:
        """Fetch a page from a file."""
        del client_hash
        response = Mock()
        response.status_code = requests.codes.ok
        response.content = self.get_path(templates).read_bytes()
        return response

    def get_path(self, templates: list[dict[str, str]]) -> Path:
        """Get the path to the first page that exists as a file."""
        for template in templates:
            url = template["url"]
            page_name = url.split("/")[-1] or DEFAULT_PAGE
            path = Path(
                f"pages/{self.switch_model.MODEL_NAME}/{self._sequence}/{page_name}"
            )
            if path.exists():
                return path
        raise FileNotFoundError


def test_0_from_bytes_to_megabytes() -> None:
    """Test cases for _from_bytes_to_megabytes function."""
    assert _from_bytes_to_megabytes(1000000) == 1.00
    assert _from_bytes_to_megabytes(5000000) == 5.00
    assert _from_bytes_to_megabytes(123456789) == 123.46
    assert _from_bytes_to_megabytes(0) == 0.00
    assert _from_bytes_to_megabytes(-1000000) == -1.00


def test_0_netgear_switch_connector_initialization() -> None:
    """Test initialization of NetgearSwitchConnector."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    assert connector.host == "192.168.0.1"
    assert connector._password == "password"
    assert connector.switch_model is not None
    assert connector.ports == 0
    assert connector.poe_ports == []
    assert connector._switch_bootloader == "unknown"
    assert connector.sleep_time == 0.25
    assert connector._page_fetcher is not None
    assert connector._client_hash is None
    assert connector._gambit is None
    assert connector._previous_data == {}
    assert connector._loaded_switch_metadata == {}


@pytest.mark.parametrize(
    "switch_model",
    TEST_MODELS,
)
def test_autodetect_model(switch_model: type[AutodetectedSwitchModel]) -> None:
    """Test autodetect_model method."""
    page_fetcher = PyTestPageFetcher(switch_model)
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    with patch("py_netgear_plus.fetcher.requests.request") as mock_request:
        mock_response = Mock()
        with page_fetcher.get_path(switch_model.AUTODETECT_TEMPLATES).open() as file:
            mock_response.content = file.read()
        mock_response.status_code = requests.codes.ok
        mock_request.return_value = mock_response
        connector.autodetect_model()
        assert isinstance(connector.switch_model, switch_model)


@pytest.mark.parametrize(
    "switch_model",
    TEST_MODELS,
)
def test_check_login_url(switch_model: type[AutodetectedSwitchModel]) -> None:
    """Test check_login_url method."""
    page_fetcher = PyTestPageFetcher(switch_model)
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    with patch("py_netgear_plus.fetcher.requests.request") as mock_request:
        mock_response = Mock()
        with page_fetcher.get_path(switch_model.AUTODETECT_TEMPLATES).open() as file:
            mock_response.content = file.read()
        mock_response.status_code = requests.codes.ok
        mock_request.return_value = mock_response
        mock_response.status_code = requests.codes.ok
        mock_request.return_value = mock_response
        assert connector._page_fetcher.check_login_url(switch_model) is True
        assert connector._page_fetcher._login_page_response == mock_response
        checks = switch_model.CHECKS_AND_RESULTS
        if True in next(
            (check[1] for check in checks if check[0] == "check_login_form_rand"),
            [False],
        ):
            rand = connector._page_parser.parse_login_form_rand(
                connector._page_fetcher._login_page_response
            )
            assert rand is not None


@pytest.mark.parametrize(
    ("switch_model", "rand", "crypted_password", "content"),
    MODEL_PARAMETERS,
)
def test_parse_login_form_rand(
    switch_model: type[AutodetectedSwitchModel],
    rand: str,
    crypted_password: str,
    content: str,  # noqa: ARG001
) -> None:
    """Test check_login_form_rand method."""
    password = "Password1"
    connector = NetgearSwitchConnector(host="192.168.0.1", password=password)
    connector._page_fetcher._login_page_response = Mock()

    page_fetcher = PyTestPageFetcher(switch_model)
    with page_fetcher.get_path(switch_model.AUTODETECT_TEMPLATES).open() as file:
        connector._page_fetcher._login_page_response.content = file.read()

    connector._page_fetcher._login_page_response.status_code = requests.codes.ok
    assert (
        connector._page_parser.parse_login_form_rand(
            connector._page_fetcher._login_page_response
        )
        == rand
    )
    crypt_function = switch_model.CRYPT_FUNCTION
    if crypt_function == "hex_hmac_md5":
        assert hex_hmac_md5(password) == crypted_password
    elif crypt_function == "merge_hash":
        assert merge_hash(password, rand) == crypted_password
    else:
        pytest.fail(f"Unknown crypt function {crypt_function}")


@pytest.mark.parametrize(
    "switch_model",
    TEST_MODELS,
)
def test_get_unique_id(switch_model: type[AutodetectedSwitchModel]) -> None:
    """Test get_unique_id method."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.switch_model = switch_model
    assert (
        connector.get_unique_id()
        == f"{connector.switch_model.__name__.lower()}_192_168_0_1"
    )


@pytest.mark.parametrize(
    ("switch_model", "rand", "crypted_password", "content"),
    MODEL_PARAMETERS,
)
def test_get_login_password(
    switch_model: AutodetectedSwitchModel,
    rand: str,
    crypted_password: str,
    content: str,  # noqa: ARG001
) -> None:
    """Test get_login_password method."""
    password = "Password1"
    connector = NetgearSwitchConnector(host="192.168.0.1", password=password)
    with patch("py_netgear_plus.fetcher.requests.request") as mock_request:
        mock_response = Mock()
        page_name = switch_model.LOGIN_TEMPLATE["url"].split("/")[-1] or DEFAULT_PAGE
        with Path(f"pages/{switch_model.MODEL_NAME}/0/{page_name}").open() as file:
            mock_response.content = file.read()
        mock_response.status_code = requests.codes.ok
        mock_request.return_value = mock_response
        connector._page_fetcher._login_page_response = mock_response
        crypt_function = switch_model.CRYPT_FUNCTION
        if crypt_function == "hex_hmac_md5":
            assert hex_hmac_md5(password) == crypted_password
        elif crypt_function == "merge_hash":
            assert merge_hash(password, rand) == crypted_password
        else:
            pytest.fail(f"Unknown crypt function {crypt_function}")


@pytest.mark.parametrize(
    ("switch_model", "rand", "crypted_password", "content"),
    MODEL_PARAMETERS,
)
def test_get_login_cookie(
    switch_model: AutodetectedSwitchModel,
    rand: str,
    crypted_password: str,  # noqa: ARG001
    content: str,
) -> None:
    """Test get_login_cookie method."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="Password1")
    connector.turn_on_offline_mode(f"pages/{switch_model.MODEL_NAME}/0")
    connector.autodetect_model()
    connector._page_fetcher.check_login_url(connector.switch_model)
    login_page_response = connector._page_fetcher.get_login_page_response()
    connector.turn_on_online_mode()

    # Build the expected POST body the same way PageFetcher.set_data_from_template
    # does, straight from LOGIN_TEMPLATE["params"].
    crypt_function = switch_model.CRYPT_FUNCTION
    data = {}
    login_params = connector.switch_model.LOGIN_TEMPLATE["params"]
    for param_key, param_value in login_params.items():
        if param_value.startswith("literal:"):
            data[param_key] = param_value[len("literal:") :]
        elif param_value == "_password_hash":
            if crypt_function == "hex_hmac_md5":
                data[param_key] = hex_hmac_md5(connector._password)
            elif crypt_function == "merge_hash":
                data[param_key] = merge_hash(connector._password, rand)
            else:
                pytest.fail(f"Unknown crypt function {crypt_function}")
        elif param_value == "_login_csrf_token":
            data[param_key] = connector._page_parser.parse_login_csrf_token(
                login_page_response
            )
        else:
            data[param_key] = getattr(connector._page_fetcher, param_value)

    with (
        patch("py_netgear_plus.fetcher.requests.request") as mock_request,
    ):
        mock_response = Mock()
        mock_response.status_code = requests.codes.ok
        mock_response.content = content
        mock_response.cookies.get.return_value = "cookie_value"
        # get_login_cookie() now always re-fetches the login page first (to pick
        # up a fresh csrftoken/rand) before POSTing credentials: hand back the
        # real offline-mode login page for that GET, and the mocked response
        # (built from this test's "content" param) for the login POST.
        mock_request.side_effect = [login_page_response, mock_response]
        assert connector.get_login_cookie() is True
        mock_request.assert_called()
        mock_request.assert_called_with(
            connector.switch_model.LOGIN_TEMPLATE["method"],
            connector.switch_model.LOGIN_TEMPLATE["url"].format(ip=connector.host),
            data=data,
            allow_redirects=True,
            timeout=URL_REQUEST_TIMEOUT,
            stream=True,
        )
        (cookie_name, cookie_value) = connector.get_cookie()
        assert cookie_name is not None
        assert cookie_value == "cookie_value"


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ("GS108Ev3/0/index.htm", True),
        ("GS308EP/unauthenticated.html", False),
        ("GS308EP/0/dashboard.cgi", True),
        ("GS308EP/0/portStatistics.cgi", True),
        ("GS308EPP/0/dashboard.cgi", True),
        ("GS308EPP/0/portStatistics.cgi", True),
        ("GS108EPP/0/dashboard.cgi", True),
        ("GS108EPP/0/portStatistics.cgi", True),
        ("GS316EPP/unauthenticated.html", False),
        ("GS316EPP/0/dashboard.html", True),
        ("JGS524PE/unauthenticated.html", False),
        ("JGS524PE/0/status_switch_info.htm", True),
        ("XS716E/unauthenticated.html", False),
        ("XS716E/0/system.htm", True),
        ("XS716E/0/portconf.htm", True),
        ("XS716E/0/statist.htm", True),
    ],
)
def test_is_authenticated(page: str, expected: bool) -> None:  # noqa: FBT001
    """Test is_authenticated method."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="XXXXXXXX")
    response = Mock()
    response.content = Path(f"pages/{page}").read_text()
    response.status_code = requests.codes.ok
    assert connector._page_fetcher._is_authenticated(response) is expected


@pytest.mark.parametrize(
    "switch_model",
    MODELS_FOR_GET_SWITCH_INFOS,
)
def test_get_switch_infos(switch_model: type[AutodetectedSwitchModel]) -> None:
    """Test initialization of NetgearSwitchConnector."""
    with (
        patch("py_netgear_plus.time.perf_counter", return_value=0),
        patch(
            "py_netgear_plus.NetgearSwitchConnector.fetch_page_from_templates"
        ) as mock_fetch_page_from_templates,
    ):
        page_fetcher = PyTestPageFetcher(switch_model)
        mock_fetch_page_from_templates.side_effect = page_fetcher.from_file
        connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
        with patch("py_netgear_plus.fetcher.requests.request") as mock_request:
            mock_response = Mock()
            with page_fetcher.get_path(
                switch_model.AUTODETECT_TEMPLATES
            ).open() as file:
                mock_response.content = file.read()
            mock_response.status_code = requests.codes.ok
            mock_request.return_value = mock_response
            connector.autodetect_model()
        assert isinstance(connector.switch_model, switch_model)
        connector._page_fetcher._login_page_response = Mock()
        with page_fetcher.get_path([switch_model.LOGIN_TEMPLATE]).open() as file:
            connector._page_fetcher._login_page_response.content = file.read()
        for sequence in range(2):
            connector._page_fetcher._login_page_response.status_code = requests.codes.ok
            switch_data = connector.get_switch_infos()
            with Path(
                f"pages/{switch_model.MODEL_NAME}/{sequence}/switch_infos.json"
            ).open() as file:
                validation_data = json.loads(file.read())
                assert switch_data == validation_data
            page_fetcher.next_sequence()


@pytest.mark.parametrize(
    "switch_model",
    PORT_SWITCH_MODELS,
)
def test_turn_on_and_off_port(switch_model: type[AutodetectedSwitchModel]) -> None:
    """Test turning on/off a regular port."""
    with (
        patch(
            "py_netgear_plus.NetgearSwitchConnector.fetch_page_from_templates"
        ) as mock_fetch_page_from_templates,
    ):
        page_fetcher = PyTestPageFetcher(switch_model)
        mock_fetch_page_from_templates.side_effect = page_fetcher.from_file

        connector = NetgearSwitchConnector(host="192.168.0.1", password="password")

        with patch("py_netgear_plus.fetcher.requests.request") as mock_request:
            mock_response = Mock()
            with page_fetcher.get_path(
                switch_model.AUTODETECT_TEMPLATES
            ).open() as file:
                mock_response.content = file.read()
            mock_response.status_code = requests.codes.ok
            mock_request.return_value = mock_response
            connector.autodetect_model()
        assert isinstance(connector.switch_model, switch_model)

        connector._client_hash = "client_hash"
        connector._gambit = "gambit"
        connector.set_cookie("cookie_name", "cookie_value")

        response = Mock()
        response.status_code = requests.codes.ok
        response.content = b"SUCCESS"
        with patch(
            "py_netgear_plus.fetcher.requests.request",
            return_value=response,
        ) as mock_request:
            cookies = requests.cookies.RequestsCookieJar()
            cookies.set(
                str(connector.get_cookie()[0]),
                str(connector.get_cookie()[1]),
                domain=connector.host,
                path="/",
            )

            mock_request.return_value = response

            for state in ["on", "off"]:
                port = 1
                data = connector.switch_model.get_switch_port_data(port, state)
                # Mocking get_switch_infos because switch_port calls it
                with patch(
                    "py_netgear_plus.NetgearSwitchConnector.get_switch_infos",
                    return_value={
                        f"port_{port}_description": "Test",
                        f"port_{port}_flow_control": "enable",
                    },
                ):
                    assert connector.switch_port(port, state) is True
                    if state == "on":
                        assert connector.turn_on_port(port) is True
                    else:
                        assert connector.turn_off_port(port) is True

                mock_request.assert_called()
                # data will be updated by set_data_from_template inside switch_port
                # but we can check if it was called with correct url and method
                model = connector.switch_model
                expected_data = data.copy()
                expected_data[model.SWITCH_PORT_DESCRIPTION_FIELD] = "Test"
                expected_data[model.SWITCH_PORT_FLOW_CONTROL_FIELD] = (
                    model.SWITCH_PORT_FLOW_CONTROL_VALUES[True]
                )
                _add_template_params(
                    connector, model.SWITCH_PORT_TEMPLATES[0], expected_data
                )
                mock_request.assert_called_with(
                    connector.switch_model.SWITCH_PORT_TEMPLATES[0]["method"],
                    connector.switch_model.SWITCH_PORT_TEMPLATES[0]["url"].format(
                        ip=connector.host
                    ),
                    data=expected_data,
                    cookies=cookies,
                    timeout=URL_REQUEST_TIMEOUT,
                    stream=True,
                    allow_redirects=False,
                )


@pytest.mark.parametrize(
    "switch_model",
    PORT_SWITCH_MODELS,
)
def test_switch_port_uses_model_defaults_when_optional_fields_missing(
    switch_model: type[AutodetectedSwitchModel],
) -> None:
    """Test switching a port without description/flow-control data."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector._set_instance_attributes_by_model(switch_model())
    connector._client_hash = "client_hash"
    connector._gambit = "gambit"
    connector.set_cookie("cookie_name", "cookie_value")

    response = Mock()
    response.status_code = requests.codes.ok
    response.content = b"SUCCESS"
    with patch(
        "py_netgear_plus.fetcher.requests.request",
        return_value=response,
    ) as mock_request:
        cookies = requests.cookies.RequestsCookieJar()
        cookies.set(
            str(connector.get_cookie()[0]),
            str(connector.get_cookie()[1]),
            domain=connector.host,
            path="/",
        )

        port = 1
        with patch(
            "py_netgear_plus.NetgearSwitchConnector.get_switch_infos",
            return_value={},
        ):
            assert connector.switch_port(port, "off") is True

        expected_data = connector.switch_model.get_switch_port_data(port, "off").copy()
        _add_template_params(
            connector, connector.switch_model.SWITCH_PORT_TEMPLATES[0], expected_data
        )
        mock_request.assert_called_with(
            connector.switch_model.SWITCH_PORT_TEMPLATES[0]["method"],
            connector.switch_model.SWITCH_PORT_TEMPLATES[0]["url"].format(
                ip=connector.host
            ),
            data=expected_data,
            cookies=cookies,
            timeout=URL_REQUEST_TIMEOUT,
            stream=True,
            allow_redirects=False,
        )


@pytest.mark.parametrize(
    "switch_model",
    PORT_SWITCH_MODELS,
)
def test_switch_port_autodetects_before_validating_port_range(
    switch_model: type[AutodetectedSwitchModel],
) -> None:
    """Test switch_port performs lazy autodetection."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")

    def _autodetect() -> type[AutodetectedSwitchModel]:
        connector._set_instance_attributes_by_model(switch_model())
        return switch_model

    with patch.object(connector, "autodetect_model", side_effect=_autodetect):
        connector._client_hash = "client_hash"
        connector._gambit = "gambit"
        connector.set_cookie("cookie_name", "cookie_value")

        response = Mock()
        response.status_code = requests.codes.ok
        response.content = b"SUCCESS"
        with (
            patch(
                "py_netgear_plus.fetcher.requests.request",
                return_value=response,
            ),
            patch(
                "py_netgear_plus.NetgearSwitchConnector.get_switch_infos",
                return_value={},
            ),
        ):
            assert connector.turn_off_port(1) is True


@pytest.mark.parametrize(
    "switch_model",
    PORT_SWITCH_HASH_MODELS,
)
def test_switch_port_accepts_pending_apply_page(
    switch_model: type[AutodetectedSwitchModel],
) -> None:
    """Test switching a port when the switch replies with a wait page."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector._set_instance_attributes_by_model(switch_model())
    connector._client_hash = "client_hash"
    connector._gambit = "gambit"
    connector.set_cookie("cookie_name", "cookie_value")

    response = Mock()
    response.status_code = requests.codes.ok
    response.content = b"""<!DOCTYPE html>
<html>
<head>
<meta http-equiv="refresh" content = 4>
</head>
<body>Please wait...<input type='hidden' name='hash' value='4554'></body>
</html>"""

    with (
        patch(
            "py_netgear_plus.fetcher.requests.request",
            return_value=response,
        ),
        patch("py_netgear_plus.time.sleep") as mock_sleep,
        patch(
            "py_netgear_plus.NetgearSwitchConnector.get_switch_infos",
            return_value={},
        ),
    ):
        assert connector.turn_off_port(1) is True
        mock_sleep.assert_called_with(4.0)
        assert connector._client_hash == connector._page_parser.parse_client_hash(
            response
        )


@pytest.mark.parametrize(("state", "speed"), [("off", 2), ("on", 1)])
def test_switch_port_gs108ev3(state: str, speed: int) -> None:
    """GS108Ev3 sends the port's flow control and waits for its reload timer."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector._set_instance_attributes_by_model(GS108Ev3())
    connector._client_hash = "client_hash"
    connector.set_cookie("GS108SID", "cookie_value")

    response = Mock()
    response.status_code = requests.codes.ok
    response.content = Path("pages/GS108Ev3/0/status_cgi_please_wait.htm").read_bytes()

    with (
        patch(
            "py_netgear_plus.fetcher.requests.request", return_value=response
        ) as mock_request,
        patch("py_netgear_plus.time.sleep") as mock_sleep,
        patch(
            "py_netgear_plus.NetgearSwitchConnector.get_switch_infos",
            return_value={"port_8_flow_control": "Disable"},
        ),
    ):
        assert connector.switch_port(8, state) is True
    assert mock_request.call_args.kwargs["data"] == {
        "port8": "checked",
        "SPEED": speed,
        "FLOW_CONTROL": 2,
        "hash": "client_hash",
    }
    assert mock_request.call_args.args[1] == "http://192.168.0.1/status.cgi"
    mock_sleep.assert_called_with(6.0)  # window.setTimeout(..., 6000)
    assert connector._client_hash == "client_hash"  # wait page has no hash


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Enable", 1), ("Aktiviert", 1), ("Disable", 2), ("Deaktiviert", 2)],
)
def test_normalize_flow_control_texts(text: str, expected: int) -> None:
    """Flow control texts of English and German firmware are understood."""
    from py_netgear_plus import _normalize_flow_control  # noqa: PLC0415

    assert _normalize_flow_control(text) == expected


def test_parse_port_status_gs108ev3_flow_control() -> None:
    """The flow control column of status.htm is part of the port status."""
    from py_netgear_plus.parsers import create_page_parser  # noqa: PLC0415

    parser = create_page_parser("GS108Ev3")
    info_page = Mock()
    info_page.content = Path("pages/GS108Ev3/0/switch_info.htm").read_bytes()
    parser.parse_switch_metadata(info_page)  # firmware decides the page layout
    page = Mock()
    page.content = Path("pages/GS108Ev3/0/status.htm").read_bytes()
    status = parser.parse_port_status(page, 8)
    assert {s["flow_control"] for s in status.values()} == {"Deaktiviert"}
    assert status[2]["modus_speed"] == "Auto"


def test_parse_port_status_gs108ev3_fw_v2_06_17en_hidden_bootloader() -> None:
    """
    GS108Ev3 V2.06.17EN hides the bootloader (V0.00.00) and still uses API v2.

    Regression test for ha-netgear-plus#285: port status returned no ports.
    """
    from py_netgear_plus.parsers import create_page_parser  # noqa: PLC0415

    parser = create_page_parser("GS108Ev3")
    info_page = Mock()
    info_page.content = Path("pages/GS108Ev3/2/switch_info.htm").read_bytes()
    parser.parse_switch_metadata(info_page)
    page = Mock()
    page.content = Path("pages/GS108Ev3/2/status.htm").read_bytes()
    status = parser.parse_port_status(page, 8)
    assert len(status) == 8
    assert status[2]["status"] == "Up"
    assert status[2]["connection_speed"] == "1000M"


def test_get_ip_config_gs108ev3() -> None:
    """IP config is read (only) from switch_info.htm."""
    from py_netgear_plus.parsers import create_page_parser  # noqa: PLC0415

    model = GS108Ev3()
    assert model.has_ip_config_status()
    assert not model.has_ip_config()  # no write support

    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.switch_model = model
    connector._page_parser = create_page_parser("GS108Ev3")
    page = BaseResponse()
    page.status_code = requests.codes.ok
    page.content = Path("pages/GS108Ev3/0/switch_info.htm").read_bytes()
    with patch(
        "py_netgear_plus.NetgearSwitchConnector.fetch_page_from_templates",
        return_value=page,
    ) as mock_fetch:
        assert connector.get_ip_config() == {
            "dhcp": False,
            "ip_address": "192.168.178.5",
            "subnet_mask": "255.255.255.0",
            "gateway": "192.168.178.1",
        }
    assert mock_fetch.call_args.args[0] == model.IP_CONFIG_TEMPLATES

    dhcp_off = b"id='dhcp_mode' value='0'"
    assert dhcp_off in page.content
    page.content = page.content.replace(dhcp_off, b"id='dhcp_mode' value='1'")
    with patch(
        "py_netgear_plus.NetgearSwitchConnector.fetch_page_from_templates",
        return_value=page,
    ):
        assert connector.get_ip_config()["dhcp"] is True


@pytest.mark.parametrize(
    "switch_model",
    TEST_MODELS,
)
def test_turn_on_and_off_poe_port(switch_model: type[AutodetectedSwitchModel]) -> None:
    """Test turning on/off power on a PoE port."""
    with (
        patch(
            "py_netgear_plus.NetgearSwitchConnector.fetch_page_from_templates"
        ) as mock_fetch_page_from_templates,
    ):
        page_fetcher = PyTestPageFetcher(switch_model)
        mock_fetch_page_from_templates.side_effect = page_fetcher.from_file

        connector = NetgearSwitchConnector(host="192.168.0.1", password="password")

        with patch("py_netgear_plus.fetcher.requests.request") as mock_request:
            mock_response = Mock()
            with page_fetcher.get_path(
                switch_model.AUTODETECT_TEMPLATES
            ).open() as file:
                mock_response.content = file.read()
            mock_response.status_code = requests.codes.ok
            mock_request.return_value = mock_response
            connector.autodetect_model()
        assert isinstance(connector.switch_model, switch_model)
        assert isinstance(connector.switch_model.POE_PORTS, list)
        if len(connector.switch_model.POE_PORTS) == 0:
            pytest.skip(f"Model {switch_model.MODEL_NAME} has no PoE ports.")

        connector._client_hash = "client_hash"
        connector._gambit = "gambit"
        connector.set_cookie("cookie_name", "cookie_value")

        response = BaseResponse()
        response.status_code = requests.codes.ok
        response.content = b"SUCCESS"
        with patch(
            "py_netgear_plus.fetcher.requests.request",
            return_value=response,
        ) as mock_request:
            cookies = requests.cookies.RequestsCookieJar()
            cookies.set(
                str(connector.get_cookie()[0]),
                str(connector.get_cookie()[1]),
                domain=connector.host,
                path="/",
            )

            mock_request.return_value = response

            for state in ["on", "off"]:
                poe_port = connector.switch_model.POE_PORTS[0]
                if connector.switch_model.PRESERVE_POE_SETTINGS:
                    current = connector._get_current_poe_port_settings(poe_port)
                    data = connector.switch_model.get_switch_poe_port_data(
                        poe_port, state, current=current
                    )
                else:
                    data = connector.switch_model.get_switch_poe_port_data(
                        poe_port, state
                    )
                connector._page_fetcher.set_data_from_template(
                    connector.switch_model.SWITCH_POE_PORT_TEMPLATES[0], connector, data
                )
                connector.switch_poe_port(poe_port, state)
                mock_request.assert_called()
                mock_request.assert_called_with(
                    connector.switch_model.SWITCH_POE_PORT_TEMPLATES[0]["method"],
                    connector.switch_model.SWITCH_POE_PORT_TEMPLATES[0]["url"].format(
                        ip=connector.host
                    ),
                    data=data,
                    cookies=cookies,
                    timeout=URL_REQUEST_TIMEOUT,
                    stream=True,
                    allow_redirects=False,
                )


@pytest.mark.parametrize(
    ("port_suffix", "expected_cookie_port"),
    [("", None), (":80", "80"), (":1337", "1337")],
)
def test_non_standard_tcp_ports(port_suffix: str, expected_cookie_port: int) -> None:
    """Test whether cookie port and domain are split correctly."""
    response = BaseResponse()
    response.status_code = requests.codes.ok
    response.content = b"SUCCESS"
    with patch(
        "py_netgear_plus.fetcher.requests.request",
        return_value=response,
    ) as mock_request:
        mock_request.return_value = response
        host_portion = "192.168.0.1"
        concatenated = f"{host_portion}{port_suffix}"

        connector = NetgearSwitchConnector(host=concatenated, password="password")
        connector.set_cookie("demo", "demo")

        connector._page_fetcher.request("get", concatenated)

    mock_request.assert_called_once()

    assert "cookies" in mock_request.call_args.kwargs
    cookies = list(mock_request.call_args.kwargs["cookies"])

    assert len(cookies) == 1
    only_cookie: Cookie = cookies.pop()
    assert only_cookie.port == expected_cookie_port
    assert only_cookie.domain == host_portion


@pytest.mark.parametrize(
    ("switch_model", "status_code", "has_content"),
    MODELS_FOR_REBOOT,
)
def test_reboot(
    switch_model: type[AutodetectedSwitchModel],
    status_code: int,
    has_content: bool,  # noqa: FBT001
) -> None:
    """Test switch reboot."""
    if not switch_model.SWITCH_REBOOT_TEMPLATES:
        pytest.skip(f"Model {switch_model.MODEL_NAME} does not support reboot.")

    assert switch_model.SWITCH_REBOOT_TEMPLATES

    with (
        patch(
            "py_netgear_plus.NetgearSwitchConnector.fetch_page_from_templates"
        ) as mock_fetch_page_from_templates,
    ):
        page_fetcher = PyTestPageFetcher(switch_model)
        mock_fetch_page_from_templates.side_effect = page_fetcher.from_file

        connector = NetgearSwitchConnector(host="192.168.0.1", password="password")

        with patch("py_netgear_plus.fetcher.requests.request") as mock_request:
            mock_response = Mock()
            with page_fetcher.get_path(
                switch_model.AUTODETECT_TEMPLATES
            ).open() as file:
                mock_response.content = file.read()
            mock_response.status_code = requests.codes.ok
            mock_request.return_value = mock_response
            connector.autodetect_model()
        assert isinstance(connector.switch_model, switch_model)

        connector._client_hash = "client_hash"
        connector._gambit = "gambit"
        connector.set_cookie("cookie_name", "cookie_value")

        response = Mock()
        response.status_code = status_code

        # some switches don't return any content on a reboot, thus
        # we need to have the ability to not load a page
        if has_content:
            with page_fetcher.get_path(
                switch_model.SWITCH_REBOOT_TEMPLATES
            ).open() as file:
                response.content = file.read()
        else:
            response.content = None

        with patch(
            "py_netgear_plus.fetcher.requests.request",
            return_value=response,
        ) as mock_request:
            cookies = requests.cookies.RequestsCookieJar()
            cookies.set(
                str(connector.get_cookie()[0]),
                str(connector.get_cookie()[1]),
                domain=connector.host,
                path="/",
            )

            mock_request.return_value = response

            data = {}
            connector._page_fetcher.set_data_from_template(
                connector.switch_model.SWITCH_REBOOT_TEMPLATES[0], connector, data
            )

            assert connector.reboot() is True

            mock_request.assert_called()
            mock_request.assert_called_with(
                connector.switch_model.SWITCH_REBOOT_TEMPLATES[0]["method"],
                connector.switch_model.SWITCH_REBOOT_TEMPLATES[0]["url"].format(
                    ip=connector.host
                ),
                data=data,
                cookies=cookies,
                timeout=URL_REQUEST_TIMEOUT,
                stream=True,
                allow_redirects=False,
            )


class JsonApiTestHelper:
    """Helper for JSON REST API switch tests (MS3xx series)."""

    def __init__(self, model_name: str) -> None:
        """Initialize the JSON API test helper."""
        self.data_dir = Path(f"pages/{model_name}")
        self._sequence = 0

    def next_sequence(self) -> int:
        """Get the next sequence number."""
        self._sequence += 1
        return self._sequence

    @staticmethod
    def make_json_response(filepath: Path) -> Mock:
        """Create a mock response from a JSON file."""
        resp = Mock()
        resp.status_code = requests.codes.ok
        content = filepath.read_bytes()
        resp.content = content
        resp.json.return_value = json.loads(content)
        return resp

    def mock_json_request(self, method: str, url: str, **kwargs: dict) -> Mock:  # noqa: ARG002
        """Mock json_request based on URL."""
        if "/api/system/status" in url:
            return self.make_json_response(self.data_dir / "system_status.json")
        if "/api/system/login" in url:
            return self.make_json_response(self.data_dir / "login.json")
        if "/api/login_session" in url:
            return self.make_json_response(self.data_dir / "login_session.json")
        if "/api/ports/statistics" in url:
            return self.make_json_response(
                self.data_dir / str(self._sequence) / "ports_statistics.json"
            )
        if "/api/ports" in url:
            return self.make_json_response(
                self.data_dir / str(self._sequence) / "ports.json"
            )
        resp = Mock()
        resp.status_code = requests.codes.not_found
        return resp


JSON_API_MODELS = [
    (MS305E, 5),
    (MS308E, 8),
]


@pytest.mark.parametrize(
    ("switch_model", "expected_ports"),
    JSON_API_MODELS,
)
def test_json_api_autodetect_model(
    switch_model: type[AutodetectedSwitchModel],
    expected_ports: int,
) -> None:
    """Test autodetect_model for JSON REST API switches."""
    helper = JsonApiTestHelper(switch_model.MODEL_NAME)
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    with patch.object(
        connector._page_fetcher, "json_request", side_effect=helper.mock_json_request
    ):
        connector.autodetect_model()
    assert isinstance(connector.switch_model, switch_model)
    assert connector.switch_model.MODEL_NAME == switch_model.MODEL_NAME
    assert connector.ports == expected_ports


@pytest.mark.parametrize(
    ("switch_model", "expected_ports"),
    JSON_API_MODELS,
)
def test_json_api_get_login_cookie(
    switch_model: type[AutodetectedSwitchModel],
    expected_ports: int,  # noqa: ARG001
) -> None:
    """Test get_login_cookie for JSON REST API switches."""
    helper = JsonApiTestHelper(switch_model.MODEL_NAME)
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    with patch.object(
        connector._page_fetcher, "json_request", side_effect=helper.mock_json_request
    ):
        connector.autodetect_model()
        assert connector.get_login_cookie() is True
        assert connector._page_fetcher.has_bearer_token() is True
        # Second call should return True without re-login
        assert connector.get_login_cookie() is True


class RefererRequiringFirmware:
    """Fake MS3xx firmware: HTTP 400 errCode -2 unless Referer is the switch."""

    def __init__(self, helper: JsonApiTestHelper, host: str) -> None:
        """Initialize the fake firmware."""
        self.helper = helper
        self.referer = f"http://{host}/"
        self.calls: list[tuple[str, str, dict[str, str]]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> Mock:
        """Answer like the firmware: reject unless the Referer matches."""
        headers = kwargs.get("headers") or {}
        self.calls.append((method, url, headers))
        if headers.get("Referer") != self.referer:
            resp = Mock()
            resp.status_code = requests.codes.bad_request
            resp.json.return_value = {
                "errCode": -2,
                "paraMsgs": [{"object": "unauthorized", "objectValue": "user"}],
            }
            return resp
        return self.helper.mock_json_request(method, url)


@pytest.mark.parametrize(
    ("switch_model", "expected_ports"),
    JSON_API_MODELS,
)
def test_json_api_sends_referer(
    switch_model: type[AutodetectedSwitchModel],
    expected_ports: int,
) -> None:
    """Test that every JSON REST API call carries the switch's Referer."""
    host = "192.168.0.1"
    helper = JsonApiTestHelper(switch_model.MODEL_NAME)
    firmware = RefererRequiringFirmware(helper, host)
    connector = NetgearSwitchConnector(host=host, password="password")
    with patch("py_netgear_plus.fetcher.requests.request") as mock_request:
        mock_request.side_effect = firmware.request
        connector.autodetect_model()
        assert connector.get_login_cookie() is True
        connector._json_api_fetch(connector.switch_model.PORT_STATUS_TEMPLATES)
    assert connector.ports == expected_ports
    methods_and_urls = {(method, url) for method, url, _ in firmware.calls}
    # autodetect, login, login session and a post-login read were all exercised
    assert ("patch", f"http://{host}/api/system/login") in methods_and_urls
    assert ("post", f"http://{host}/api/login_session") in methods_and_urls
    assert ("get", f"http://{host}/api/ports") in methods_and_urls
    assert all(
        headers.get("Referer") == f"http://{host}/" for _, _, headers in firmware.calls
    )


@pytest.mark.parametrize(
    ("switch_model", "expected_ports"),
    JSON_API_MODELS,
)
def test_json_api_delete_login_cookie(
    switch_model: type[AutodetectedSwitchModel],
    expected_ports: int,  # noqa: ARG001
) -> None:
    """Test delete_login_cookie for JSON REST API switches."""
    helper = JsonApiTestHelper(switch_model.MODEL_NAME)
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    with patch.object(
        connector._page_fetcher, "json_request", side_effect=helper.mock_json_request
    ):
        connector.autodetect_model()
        connector.get_login_cookie()
    assert connector._page_fetcher.has_bearer_token() is True
    connector.delete_login_cookie()
    assert connector._page_fetcher.has_bearer_token() is False


@pytest.mark.parametrize(
    ("switch_model", "expected_ports"),
    JSON_API_MODELS,
)
def test_json_api_get_unique_id(
    switch_model: type[AutodetectedSwitchModel],
    expected_ports: int,  # noqa: ARG001
) -> None:
    """Test get_unique_id for JSON REST API switches."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.switch_model = switch_model
    expected = f"{switch_model.MODEL_NAME.lower()}_192_168_0_1"
    assert connector.get_unique_id() == expected


@pytest.mark.parametrize(
    ("switch_model", "expected_ports"),
    JSON_API_MODELS,
)
def test_json_api_get_switch_infos(
    switch_model: type[AutodetectedSwitchModel],
    expected_ports: int,  # noqa: ARG001
) -> None:
    """Test get_switch_infos for JSON REST API switches."""
    helper = JsonApiTestHelper(switch_model.MODEL_NAME)
    with patch("py_netgear_plus.time.perf_counter", return_value=0):
        connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
        with patch.object(
            connector._page_fetcher,
            "json_request",
            side_effect=helper.mock_json_request,
        ):
            connector.autodetect_model()
            connector.get_login_cookie()

        for sequence in range(2):
            with patch.object(
                connector._page_fetcher,
                "json_request",
                side_effect=helper.mock_json_request,
            ):
                switch_data = connector.get_switch_infos()
            with Path(
                f"pages/{switch_model.MODEL_NAME}/{sequence}/switch_infos.json"
            ).open() as file:
                validation_data = json.loads(file.read())
                assert switch_data == validation_data
            helper.next_sequence()


def test_fetch_page_from_templates_timeout_backs_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Timeout-shaped failure retries via backoff, not via get_login_cookie."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.switch_model = GS308EP()
    connector.RETRY_BACKOFF_SECONDS = 0  # speed test

    calls = {"count": 0}
    good = BaseResponse()
    good.status_code = requests.codes.ok
    good.content = b"OK"
    bad = BaseResponse()
    bad.status_code = None  # simulate timeout
    bad.content = b""

    def fake_fetch(*_a: object, **_kw: object) -> BaseResponse:
        calls["count"] += 1
        return bad if calls["count"] == 1 else good

    relogin_called = {"count": 0}

    def fake_login() -> bool:
        relogin_called["count"] += 1
        return True

    monkeypatch.setattr(connector, "fetch_page", fake_fetch)
    monkeypatch.setattr(connector, "get_login_cookie", fake_login)

    result = connector.fetch_page_from_templates(
        [{"method": "get", "url": "http://{ip}/vlan.cgi"}]
    )
    assert result is good
    assert calls["count"] == 2
    assert relogin_called["count"] == 0  # timeout path must not re-login


def test_json_api_fetch_timeout_backs_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Timeout-shaped failure on the JSON API path retries via backoff too (#176)."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.switch_model = MS305E()
    connector.RETRY_BACKOFF_SECONDS = 0  # speed test

    calls = {"count": 0}
    good = BaseResponse()
    good.status_code = requests.codes.ok
    good.content = b'{"ports": []}'
    bad = BaseResponse()
    bad.status_code = None  # simulate timeout
    bad.content = b""

    def fake_json_request(*_a: object, **_kw: object) -> BaseResponse:
        calls["count"] += 1
        return bad if calls["count"] == 1 else good

    login_called = {"count": 0}

    def fake_login() -> bool:
        login_called["count"] += 1
        return True

    monkeypatch.setattr(connector._page_fetcher, "json_request", fake_json_request)
    monkeypatch.setattr(connector, "_json_api_login", fake_login)

    result = connector._json_api_fetch(connector.switch_model.PORT_STATUS_TEMPLATES)
    assert result is good
    assert calls["count"] == 2
    assert login_called["count"] == 0  # timeout path must not re-login


def test_parse_vlan_status_gs308ep() -> None:
    """Parse the captured GS308EP vlan.cgi page."""
    from py_netgear_plus.parsers import GS30xSeries as GS30xParser  # noqa: PLC0415

    page = Mock()
    page.status_code = requests.codes.ok
    page.content = Path("pages/GS308EP/0/vlan.cgi").read_bytes()
    parser = GS30xParser()
    result = parser.parse_vlan_status(page)
    assert result["mode"] == "adv8021Q"
    assert set(result["vlans"].keys()) >= {1, 100}
    assert result["vlans"][100]["name"] == "Internal"
    assert result["vlans"][100]["cfg"][1] == "E"
    assert result["vlans"][100]["cfg"][2] == "T"
    # Ports 3..8 should be Untagged members of VLAN 100 per captured state.
    for port in range(3, 9):
        assert result["vlans"][100]["cfg"][port] == "U"
    assert set(result["ports"].keys()) == set(range(1, 9))


GS108EV3_PAGES = Path("pages/GS108Ev3/0")


class _FakeGS108Ev3VLANs:
    """
    Serve GS108Ev3 VLAN pages derived from the factory-default fixtures.

    ``vlans`` maps VLAN ID -> hiddenMem (1=untagged, 2=tagged, 3=excluded),
    ``pvids`` maps port -> PVID. Without arguments the captured default
    pages (VLAN 1 untagged on all ports, PVID 1) are served unchanged.
    POSTs change the state like the switch's forms do. A POST to
    8021qMembe.cgi with VLAN_ID != VLAN_ID_HD only switches the shown VLAN;
    ``shown_instead`` makes it answer with a different VLAN than requested.
    ``ignore_writes`` makes the switch accept but not apply any change.
    """

    MODE_PAGES = ("8021qCf.htm", "portBsdBsc.htm", "portBsdAdv.htm")

    def __init__(
        self,
        vlans: dict[int, str] | None = None,
        pvids: dict[int, int] | None = None,
        shown_instead: dict[int, int] | None = None,
        disabled_pages: tuple[str, ...] = (),
        *,
        ignore_writes: bool = False,
    ) -> None:
        self.vlans = vlans or {1: "11111111"}
        self.pvids = pvids or {}
        self.shown_instead = shown_instead or {}
        self.disabled_pages = disabled_pages
        self.ignore_writes = ignore_writes
        self.posts: list[dict] = []
        self.post_pages: list[str] = []

    def _read(self, page_name: str) -> str:
        if page_name in self.disabled_pages:
            page_name = "8021qBasic.htm"  # 'Disable' radio checked
        return (GS108EV3_PAGES / page_name).read_text(encoding="utf-8")

    def _overview(self) -> str:
        page = self._read("8021qCf.htm")
        if "8021qCf.htm" in self.disabled_pages:
            return page
        row = re.search(r'<tr class="vlanID".*?</tr>\n', page, re.DOTALL)
        assert row
        rows = "".join(
            row.group(0)
            .replace('value="1"', f'value="{vlan_id}"')
            .replace('name="vlanck0"', f'name="vlanck{index}"')
            for index, vlan_id in enumerate(self.vlans)
        )
        page = page.replace(
            "name='vlanNum' value='1'", f"name='vlanNum' value='{len(self.vlans)}'"
        )
        return page.replace(row.group(0), rows)

    def _membership(self, vlan_id: int) -> str:
        page = self._read("8021qMembe.htm")
        options = "".join(
            f'<option value="{v}"{" selected" if v == vlan_id else ""}>{v}</option>'
            for v in self.vlans
        )
        page = re.sub(r'<option value="1" selected>1</option>', options, page, count=1)
        page = page.replace(
            'name="VLAN_ID_HD" value="1"', f'name="VLAN_ID_HD" value="{vlan_id}"'
        )
        return page.replace('value="11111111"', f'value="{self.vlans[vlan_id]}"')

    def _pvids(self) -> str:
        page = self._read("portPVID.htm")
        ports = iter(range(1, 9))
        return re.sub(
            r'(<td class="def" sel="input">)1(</td>)',
            lambda m: f"{m.group(1)}{self.pvids.get(next(ports), 1)}{m.group(2)}",
            page,
        )

    def _post_overview(self, data: dict) -> None:
        if data.get("ACTION") == "Add":
            self.vlans[int(data["ADD_VLANID"])] = "33333333"
            self.vlans = dict(sorted(self.vlans.items()))
        elif data.get("ACTION") == "Delete":
            for key, value in data.items():
                if key.startswith("vlanck"):
                    del self.vlans[int(value)]
        elif data.get("status") == "Disable":
            self.disabled_pages = self.MODE_PAGES
        elif data.get("status") == "Enable":  # mode change erases all VLANs
            self.disabled_pages = ()
            self.vlans, self.pvids = {1: "11111111"}, {}

    def _post(self, page_name: str, data: dict) -> str:
        self.posts.append(dict(data))
        self.post_pages.append(page_name)
        apply = not self.ignore_writes
        if page_name == "8021qMembe.cgi":
            requested = int(data["VLAN_ID"])
            if data["VLAN_ID_HD"] != data["VLAN_ID"]:  # dropdown change
                return self._membership(self.shown_instead.get(requested, requested))
            if apply:
                self.vlans[requested] = data["hiddenMem"]
            return self._membership(requested)
        if page_name == "8021qCf.cgi":
            if apply:
                self._post_overview(data)
            return self._overview()
        assert page_name == "portPVID.cgi"
        if apply:
            for key in data:
                if key.startswith("port") and key[4:].isdigit():
                    self.pvids[int(key[4:])] = int(data["pvid"])
        return self._pvids()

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
            content = self._post(page_name, data)
        elif page_name in self.disabled_pages:
            content = self._read(page_name)
        elif page_name == "8021qCf.htm":
            content = self._overview()
        elif page_name == "8021qMembe.htm":
            content = self._membership(next(iter(self.vlans)))
        elif page_name == "portPVID.htm":
            content = self._pvids()
        else:
            content = self._read(page_name)
        response = BaseResponse()
        response.status_code = requests.codes.ok
        response.content = content.encode("utf-8")
        return response

    def connector(self) -> NetgearSwitchConnector:
        from py_netgear_plus.parsers import create_page_parser  # noqa: PLC0415

        connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
        connector.switch_model = GS108Ev3()
        connector._page_parser = create_page_parser("GS108Ev3")
        connector.fetch_page = self.fetch_page  # type: ignore[method-assign]
        connector.VLAN_MODE_SETTLE_SECONDS = 0
        return connector


def test_vlan_status_gs108ev3_default() -> None:
    """Factory-default 802.1Q state: VLAN 1 untagged on all ports, PVID 1."""
    switch = _FakeGS108Ev3VLANs()
    result = switch.connector().vlan_status()

    assert result["mode"] == "adv8021Q"
    assert list(result["vlans"]) == [1]
    assert result["vlans"][1]["name"] is None
    assert result["vlans"][1]["members"] == list(range(1, 9))
    assert set(result["vlans"][1]["cfg"].values()) == {VLANMember.UNTAGGED}
    assert result["ports"] == {
        port: {"name": None, "pvid": 1, "vlans": {1: VLANMember.UNTAGGED}}
        for port in range(1, 9)
    }
    assert switch.posts == []  # single VLAN: no dropdown request needed


def test_vlan_status_gs108ev3_multiple_vlans() -> None:
    """Read every VLAN by replaying the web UI's VLAN dropdown."""
    switch = _FakeGS108Ev3VLANs(
        vlans={1: "11111133", 10: "23333313", 20: "23333331"},
        pvids={7: 10, 8: 20},
    )
    result = switch.connector().vlan_status()

    assert list(result["vlans"]) == [1, 10, 20]
    assert result["vlans"][1]["members"] == [1, 2, 3, 4, 5, 6]
    # 1 = untagged, 2 = tagged on GS108Ev3 (swapped compared to GS30x)
    assert result["vlans"][10]["members"] == [1, 7]
    assert result["vlans"][10]["cfg"][1] == VLANMember.TAGGED
    assert result["vlans"][10]["cfg"][7] == VLANMember.UNTAGGED
    assert result["vlans"][10]["cfg"][2] == VLANMember.EXCLUDED

    assert result["ports"][1]["vlans"] == {
        1: VLANMember.UNTAGGED,
        10: VLANMember.TAGGED,
        20: VLANMember.TAGGED,
    }
    assert result["ports"][7] == {
        "name": None,
        "pvid": 10,
        "vlans": {10: VLANMember.UNTAGGED},
    }
    assert result["ports"][8]["pvid"] == 20

    # Each dropdown POST carries the previously shown VLAN and its
    # unchanged membership, exactly like the web UI.
    assert switch.posts == [
        {"VLAN_ID": "10", "VLAN_ID_HD": "1", "hiddenMem": "11111133",
         "hash": "deadbeefdeadbeefdeadbeefdeadbeef"},
        {"VLAN_ID": "20", "VLAN_ID_HD": "10", "hiddenMem": "23333313",
         "hash": "deadbeefdeadbeefdeadbeefdeadbeef"},
    ]  # fmt: skip


def test_vlan_status_gs108ev3_aborts_on_unexpected_vlan() -> None:
    """Stop reading when the switch shows another VLAN than requested."""
    from py_netgear_plus import VLANStatusReadError  # noqa: PLC0415

    switch = _FakeGS108Ev3VLANs(
        vlans={1: "11111133", 10: "23333313", 20: "23333331", 30: "23333333"},
        shown_instead={20: 10},
    )
    with pytest.raises(VLANStatusReadError):
        switch.connector().vlan_status()
    assert [p["VLAN_ID"] for p in switch.posts] == ["10", "20"]


def test_vlan_status_gs108ev3_no_vlan_mode() -> None:
    """With every mode page disabled, report noVlan without reading VLANs."""
    switch = _FakeGS108Ev3VLANs(
        disabled_pages=("8021qCf.htm", "portBsdBsc.htm", "portBsdAdv.htm"),
    )
    assert switch.connector().vlan_status() == {
        "mode": "noVlan",
        "vlans": {},
        "ports": {},
    }


GS108EV3_HASH = "deadbeefdeadbeefdeadbeefdeadbeef"


def test_add_vlan_gs108ev3() -> None:
    """Add creates the VLAN ID, then applies its port membership."""
    switch = _FakeGS108Ev3VLANs()
    assert switch.connector().add_vlan(10, None, "TEEEEEEU")

    assert switch.vlans == {1: "11111111", 10: "23333331"}
    # Add, show VLAN 10, apply, show VLAN 10 again to verify.
    assert switch.post_pages == ["8021qCf.cgi"] + ["8021qMembe.cgi"] * 3
    assert switch.posts[3]["VLAN_ID_HD"] == "1"
    # Same fields the browser submits on 'Add'.
    assert switch.posts[0] == {
        "status": "Enable",
        "hiddVlan": "",
        "ADD_VLANID": "10",
        "vlanNum": "1",
        "hash": GS108EV3_HASH,
        "ACTION": "Add",
    }
    # Switch the membership page to VLAN 10, then apply.
    assert switch.posts[1]["VLAN_ID"] == "10"
    assert switch.posts[1]["VLAN_ID_HD"] == "1"
    assert switch.posts[1]["hiddenMem"] == "11111111"
    assert switch.posts[2] == {
        "VLAN_ID": "10",
        "VLAN_ID_HD": "10",
        "hiddenMem": "23333331",
        "hash": GS108EV3_HASH,
    }


def test_add_existing_vlan_gs108ev3_fails() -> None:
    """Adding a VLAN ID that exists sends nothing."""
    switch = _FakeGS108Ev3VLANs(vlans={1: "11111111", 10: "33333333"})
    assert not switch.connector().add_vlan(10, None, "TEEEEEEU")
    assert switch.posts == []


def test_edit_vlan_gs108ev3() -> None:
    """Edit only rewrites the membership; unchanged membership sends nothing."""
    switch = _FakeGS108Ev3VLANs(vlans={1: "11111111", 10: "33333333"})
    connector = switch.connector()
    assert connector.edit_vlan(10, None, ["Tagged", "Untagged"] + ["Excluded"] * 6)
    assert switch.vlans[10] == "21333333"
    assert switch.vlans[1] == "11111111"

    switch.posts.clear()
    assert connector.edit_vlan(10, None, "TUEEEEEE")
    assert all(p["VLAN_ID"] != p["VLAN_ID_HD"] for p in switch.posts)


@pytest.mark.parametrize("ports_config", [None, "TUE", "TUEEEEEX", "TUEEEEEEE"])
def test_edit_vlan_gs108ev3_rejects_invalid_ports(ports_config: str | None) -> None:
    """Invalid ports_config raises before anything is sent."""
    from py_netgear_plus.models import InvalidAdvancedVLANActionError  # noqa: PLC0415

    switch = _FakeGS108Ev3VLANs()
    with pytest.raises(InvalidAdvancedVLANActionError):
        switch.connector().edit_vlan(1, None, ports_config)
    with pytest.raises(InvalidAdvancedVLANActionError):
        switch.connector().add_vlan(10, None, ports_config or "TUE")
    assert switch.posts == []


def test_remove_vlan_gs108ev3() -> None:
    """Delete ticks the row of the VLAN like the browser does."""
    switch = _FakeGS108Ev3VLANs(vlans={1: "11111111", 10: "33333333", 20: "33333333"})
    connector = switch.connector()
    assert connector.remove_vlan(10)
    assert list(switch.vlans) == [1, 20]
    assert switch.posts == [
        {
            "status": "Enable",
            "hiddVlan": "",
            "ADD_VLANID": "",
            "vlanNum": "3",
            "vlanck1": "10",
            "hash": GS108EV3_HASH,
            "ACTION": "Delete",
        }
    ]
    assert not connector.remove_vlan(10)  # no longer exists
    assert len(switch.posts) == 1


def test_set_vlan_pvid_gs108ev3() -> None:
    """PVID is set for the ticked port only."""
    switch = _FakeGS108Ev3VLANs(vlans={1: "11111111", 10: "33333331"})
    connector = switch.connector()
    assert connector.set_vlan_pvid(8, 10)
    assert switch.pvids == {8: 10}
    assert switch.posts == [{"port8": "checked", "pvid": "10", "hash": GS108EV3_HASH}]
    assert connector.set_vlan_pvid(8, 10)  # unchanged: nothing sent
    assert len(switch.posts) == 1


def test_vlan_writes_gs108ev3_report_ignored_changes() -> None:
    """A change the switch did not apply is reported as failure."""
    switch = _FakeGS108Ev3VLANs(
        vlans={1: "11111111", 10: "33333333"}, ignore_writes=True
    )
    connector = switch.connector()
    assert not connector.add_vlan(20)
    assert not connector.edit_vlan(10, None, "TEEEEEEU")
    assert not connector.remove_vlan(10)
    assert not connector.set_vlan_pvid(8, 10)
    assert not connector.set_vlan_mode("noVlan")


def test_set_vlan_mode_gs108ev3() -> None:
    """Disable advanced 802.1Q for noVlan; same mode sends nothing."""
    switch = _FakeGS108Ev3VLANs()
    connector = switch.connector()
    assert connector.set_vlan_mode("adv8021Q")
    assert switch.posts == []

    assert connector.set_vlan_mode("noVlan")
    assert switch.post_pages == ["8021qCf.cgi"]
    assert switch.posts[0]["status"] == "Disable"
    assert "ACTION" not in switch.posts[0] or switch.posts[0]["ACTION"] == ""
    assert connector.vlan_status()["mode"] == "noVlan"


def test_apply_vlan_config_gs108ev3() -> None:
    """End to end: reconcile the default state against a desired config."""
    switch = _FakeGS108Ev3VLANs()
    connector = switch.connector()
    summary = connector.apply_vlan_config(
        {
            "mode": "adv8021Q",
            "vlans": {
                1: {"ports_config": "UUUUUUUE"},
                10: {"ports_config": "TEEEEEEU"},
            },
            "pvids": {8: 10},
        }
    )
    assert summary["added"] == [10]
    assert summary["edited"] == [1]
    assert summary["pvids_set"] == [(8, 10)]
    assert summary["failed"] == []
    assert switch.vlans == {1: "11111113", 10: "23333331"}
    assert switch.pvids == {8: 10}


def test_vlan_calls_raise_on_unsupported_model() -> None:
    """Switches without VLAN templates must raise NotImplementedError."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    # Default switch_model is AutodetectedSwitchModel — all VLAN template
    # class vars are empty.
    with pytest.raises(NotImplementedError):
        connector.vlan_status()
    with pytest.raises(NotImplementedError):
        connector.set_vlan_mode("adv8021Q")
    with pytest.raises(NotImplementedError):
        connector.add_vlan(100, "x", "U" * 8)
    with pytest.raises(NotImplementedError):
        connector.edit_vlan(1, "x", "U" * 8)
    with pytest.raises(NotImplementedError):
        connector.remove_vlan(1)
    with pytest.raises(NotImplementedError):
        connector.set_vlan_pvid(1, 1)


def _make_connector_for_vlan(current: dict) -> NetgearSwitchConnector:
    """
    Build a connector with VLAN methods mocked.

    `current` is what vlan_status() will return.
    """
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.vlan_status = Mock(return_value=current)  # type: ignore[method-assign]
    connector.set_vlan_mode = Mock(return_value=True)  # type: ignore[method-assign]
    connector.add_vlan = Mock(return_value=True)  # type: ignore[method-assign]
    connector.edit_vlan = Mock(return_value=True)  # type: ignore[method-assign]
    connector.remove_vlan = Mock(return_value=True)  # type: ignore[method-assign]
    connector.set_vlan_pvid = Mock(return_value=True)  # type: ignore[method-assign]
    return connector


def _ports_cfg(letters: str) -> dict[int, str]:
    """Convert 'TUUUUUUE' to {1: 'T', 2: 'U', ...}."""
    return {i + 1: c for i, c in enumerate(letters)}


def test_apply_vlan_config_noop() -> None:
    """Identical config should trigger no mutating calls."""
    current = {
        "mode": "adv8021Q",
        "vlans": {
            1: {"name": "default", "members": [1], "cfg": _ports_cfg("UUUUUUUU")},
        },
        "ports": {p: {"name": f"p{p}", "pvid": 1, "vlans": {}} for p in range(1, 9)},
    }
    connector = _make_connector_for_vlan(current)
    config = {
        "mode": "adv8021Q",
        "vlans": {1: {"name": "default", "ports_config": "UUUUUUUU"}},
        "pvids": dict.fromkeys(range(1, 9), 1),
    }
    summary = connector.apply_vlan_config(config)
    connector.set_vlan_mode.assert_not_called()
    connector.add_vlan.assert_not_called()
    connector.edit_vlan.assert_not_called()
    connector.remove_vlan.assert_not_called()
    connector.set_vlan_pvid.assert_not_called()
    assert summary["added"] == []
    assert summary["edited"] == []
    assert summary["pvids_set"] == []


def test_apply_vlan_config_add_and_pvid() -> None:
    """Missing VLAN should be added, differing PVIDs set."""
    current = {
        "mode": "adv8021Q",
        "vlans": {
            1: {"name": "default", "members": [1], "cfg": _ports_cfg("UUUUUUUU")},
        },
        "ports": {p: {"name": f"p{p}", "pvid": 1, "vlans": {}} for p in range(1, 9)},
    }
    connector = _make_connector_for_vlan(current)
    config = {
        "mode": "adv8021Q",
        "vlans": {
            1: {"name": "default", "ports_config": "UUUUUUUU"},
            100: {"name": "Internal", "ports_config": "TUUUUUUE"},
        },
        "pvids": {2: 100, 3: 100},
    }
    summary = connector.apply_vlan_config(config)
    connector.add_vlan.assert_called_once_with(100, "Internal", "TUUUUUUE", False, 6)  # noqa: FBT003
    assert connector.set_vlan_pvid.call_count == 2
    assert summary["added"] == [100]
    assert sorted(summary["pvids_set"]) == [(2, 100), (3, 100)]


def test_apply_vlan_config_edit_when_ports_differ() -> None:
    """VLAN with same id but different membership should be edited."""
    current = {
        "mode": "adv8021Q",
        "vlans": {
            100: {
                "name": "Internal",
                "members": [1],
                "cfg": _ports_cfg("TUUUUUUE"),
            },
        },
        "ports": {p: {"name": f"p{p}", "pvid": 1, "vlans": {}} for p in range(1, 9)},
    }
    connector = _make_connector_for_vlan(current)
    config = {
        "mode": "adv8021Q",
        "vlans": {100: {"name": "Internal", "ports_config": "TUUUUUUU"}},
    }
    summary = connector.apply_vlan_config(config)
    connector.edit_vlan.assert_called_once()
    assert summary["edited"] == [100]


def test_apply_vlan_config_strict_removes_and_keeps_vlan1() -> None:
    """strict=True removes extras except VLAN 1 (unless listed)."""
    current = {
        "mode": "adv8021Q",
        "vlans": {
            1: {"name": "default", "members": [1], "cfg": _ports_cfg("UUUUUUUU")},
            200: {"name": "Guest", "members": [2], "cfg": _ports_cfg("UUUUUUUU")},
            300: {"name": "Other", "members": [3], "cfg": _ports_cfg("UUUUUUUU")},
        },
        "ports": {p: {"name": f"p{p}", "pvid": 1, "vlans": {}} for p in range(1, 9)},
    }
    connector = _make_connector_for_vlan(current)
    config = {
        "mode": "adv8021Q",
        "vlans": {200: {"name": "Guest", "ports_config": "UUUUUUUU"}},
    }
    summary = connector.apply_vlan_config(config, strict=True)
    connector.remove_vlan.assert_called_once_with(300)
    assert summary["removed"] == [300]
    assert 1 in summary["skipped"]


def test_apply_vlan_config_tracks_failures() -> None:
    """When a sub-call returns False, the operation lands in summary['failed']."""
    current = {
        "mode": "adv8021Q",
        "vlans": {
            1: {"name": "default", "members": [1], "cfg": _ports_cfg("UUUUUUUU")},
        },
        "ports": {p: {"name": f"p{p}", "pvid": 1, "vlans": {}} for p in range(1, 9)},
    }
    connector = _make_connector_for_vlan(current)
    connector.add_vlan = Mock(return_value=False)  # type: ignore[method-assign]
    config = {
        "mode": "adv8021Q",
        "vlans": {
            1: {"name": "default", "ports_config": "UUUUUUUU"},
            100: {"name": "Internal", "ports_config": "TUUUUUUE"},
        },
    }
    summary = connector.apply_vlan_config(config)
    assert summary["added"] == []
    assert ("add", 100) in summary["failed"]


def test_apply_vlan_config_order_pvid_before_edit() -> None:
    """Edits must be issued after PVIDs to avoid the silent-200 quirk."""
    current = {
        "mode": "adv8021Q",
        "vlans": {
            1: {"name": "default", "members": [1], "cfg": _ports_cfg("UUUUUUUU")},
            100: {"name": "Internal", "members": [2], "cfg": _ports_cfg("EUUUUUUU")},
        },
        "ports": {p: {"name": f"p{p}", "pvid": 1, "vlans": {}} for p in range(1, 9)},
    }
    connector = _make_connector_for_vlan(current)
    call_order: list[str] = []
    connector.edit_vlan = Mock(  # type: ignore[method-assign]
        side_effect=lambda *_a, **_kw: call_order.append("edit") or True
    )
    connector.set_vlan_pvid = Mock(  # type: ignore[method-assign]
        side_effect=lambda *_a, **_kw: call_order.append("pvid") or True
    )
    config = {
        "mode": "adv8021Q",
        "vlans": {
            1: {"name": "default", "ports_config": "UEEEEEEE"},
            100: {"name": "Internal", "ports_config": "EUUUUUUU"},
        },
        "pvids": {2: 100, 3: 100},
    }
    connector.apply_vlan_config(config)
    # Every "pvid" must appear before any "edit".
    assert "pvid" in call_order
    assert "edit" in call_order
    assert call_order.index("edit") > max(
        i for i, op in enumerate(call_order) if op == "pvid"
    )


def test_apply_vlan_config_switches_mode() -> None:
    """Mode mismatch should call set_vlan_mode and re-fetch status."""
    states = [
        {"mode": "noVlan", "vlans": {}, "ports": {}},
        {
            "mode": "adv8021Q",
            "vlans": {
                1: {
                    "name": "default",
                    "members": [1],
                    "cfg": _ports_cfg("UUUUUUUU"),
                },
            },
            "ports": {
                p: {"name": f"p{p}", "pvid": 1, "vlans": {}} for p in range(1, 9)
            },
        },
    ]
    connector = _make_connector_for_vlan(states[0])
    connector.vlan_status = Mock(side_effect=states)  # type: ignore[method-assign]
    config = {
        "mode": "adv8021Q",
        "vlans": {1: {"name": "default", "ports_config": "UUUUUUUU"}},
    }
    connector.apply_vlan_config(config)
    connector.set_vlan_mode.assert_called_once_with("adv8021Q")


def test_vlan_member_enum_roundtrip() -> None:
    """VLANMember value is the letter; web_code and from_web_code match."""
    from py_netgear_plus.models import VLANMember  # noqa: PLC0415

    assert VLANMember.TAGGED == "T"
    assert VLANMember.UNTAGGED == "U"
    assert VLANMember.EXCLUDED == "E"
    assert VLANMember.TAGGED.name.capitalize() == "Tagged"
    assert VLANMember.TAGGED.web_code == "1"
    assert VLANMember.UNTAGGED.web_code == "2"
    assert VLANMember.EXCLUDED.web_code == "3"
    for code in ("1", "2", "3"):
        assert VLANMember.from_web_code(code).web_code == code


def test_set_vlan_pvid_decodes_short_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """Short '@port@vlan@' response triggers PortNotVLANMemberError."""
    from py_netgear_plus import PortNotVLANMemberError  # noqa: PLC0415

    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.switch_model = GS308EP()
    connector._client_hash = "deadbeef"

    fake_resp = Mock()
    fake_resp.status_code = requests.codes.ok
    fake_resp.content = b"@2@(100)"

    monkeypatch.setattr(
        connector._page_fetcher, "request", lambda *_a, **_kw: fake_resp
    )
    monkeypatch.setattr(
        connector._page_fetcher,
        "set_data_from_template",
        lambda *_a, **_kw: None,
    )
    with pytest.raises(PortNotVLANMemberError):
        connector.set_vlan_pvid(2, 100)


def _mock_page(path: str) -> Mock:
    """Build a Mock response wrapping fixture bytes."""
    page = Mock()
    page.status_code = requests.codes.ok
    page.content = Path(path).read_bytes()
    return page


def test_parse_port_settings_gs308ep() -> None:
    """Per-port settings parser returns one row per port with expected fields."""
    from py_netgear_plus.parsers import GS30xSeries as GS30xParser  # noqa: PLC0415

    result = GS30xParser().parse_port_settings(
        _mock_page("pages/GS308EP/0/dashboard.cgi")
    )
    assert set(result) == set(range(1, 9))
    # Port 1 of this fixture is named 'wax610b'.
    assert result[1]["name"] == "wax610b"
    for info in result.values():
        assert set(info) == {
            "name",
            "speed",
            "ingress_rate",
            "egress_rate",
            "flow_control",
        }


def test_parse_ip_config_gs308ep() -> None:
    """IP/DHCP parser pulls dhcp flag + addresses from ip_dhcp.cgi."""
    from py_netgear_plus.parsers import GS30xSeries as GS30xParser  # noqa: PLC0415

    result = GS30xParser().parse_ip_config(_mock_page("pages/GS308EP/0/ip_dhcp.cgi"))
    assert result == {
        "dhcp": True,
        "ip_address": "10.156.22.73",
        "subnet_mask": "255.255.255.0",
        "gateway": "10.156.22.1",
    }


def test_parse_client_hash_gs30x_missing_hash_explains_default_password() -> None:
    """A page without the hash input (factory default) gets a clear error (#299)."""
    response = BaseResponse()
    response.content = b"<html><head><title>Redirect to Index</title></head></html>"
    with pytest.raises(NetgearPlusPageParserError, match="factory-default password"):
        create_page_parser("GS305EP").parse_client_hash(response)


def test_parse_initial_password_hash_gs308ep() -> None:
    """Factory-state hash iframe parser pulls the hidden value."""
    from py_netgear_plus.parsers import GS30xSeries as GS30xParser  # noqa: PLC0415

    page = Mock()
    page.status_code = requests.codes.ok
    page.content = (
        b"<html><body><form>"
        b"<input type='hidden' name='hash' id='hashEle' value='abc123'>"
        b"</form></body></html>"
    )
    assert GS30xParser().parse_initial_password_hash(page) == "abc123"


def test_get_password_change_data_base64() -> None:
    """Password change builder Base64-encodes old + new passwords."""
    import base64  # noqa: PLC0415

    model = GS308EP()
    data = model.get_password_change_data("oldpw", "newpw!")
    assert data["oldPasswd"] == base64.b64encode(b"oldpw").decode()
    assert data["newPasswd"] == base64.b64encode(b"newpw!").decode()


def test_get_ip_config_data_static_and_dhcp() -> None:
    """IP-config builder maps dhcp bool to dhcpMode '0'/'1'."""
    model = GS308EP()
    static = model.get_ip_config_data(
        dhcp=False,
        ip_address="1.2.3.4",
        subnet_mask="255.255.255.0",
        gateway="1.2.3.1",
    )
    assert static == {
        "dhcpMode": "0",
        "ip_address": "1.2.3.4",
        "subnet_mask": "255.255.255.0",
        "gateway_address": "1.2.3.1",
    }
    dhcp = model.get_ip_config_data(
        dhcp=True, ip_address="", subnet_mask="", gateway=""
    )
    assert dhcp["dhcpMode"] == "1"


def test_capability_matrix() -> None:
    """New capability helpers true on GS30xEP family, false elsewhere."""
    from py_netgear_plus.models import (  # noqa: PLC0415
        GS305E,
        GS305EP,
        GS305EPP,
        GS308EP,
        GS308EPP,
        GS316EP,
        GS316EPP,
        GS108Ev3,
    )

    expected_true = (GS305EP, GS305EPP, GS308EP, GS308EPP)
    expected_false = (GS316EP, GS316EPP, GS108Ev3, GS305E)
    for cls in expected_true:
        m = cls()
        assert m.has_vlan_support(), cls.__name__
        assert m.has_port_naming(), cls.__name__
        assert m.has_ip_config(), cls.__name__
        assert m.has_password_change(), cls.__name__
    for cls in expected_false:
        m = cls()
        assert m.has_vlan_support() == (cls is GS108Ev3), cls.__name__
        assert m.has_vlan_status() == (cls is GS108Ev3), cls.__name__
        assert not m.has_port_naming(), cls.__name__
        assert not m.has_ip_config(), cls.__name__
        assert not m.has_password_change(), cls.__name__


@pytest.mark.parametrize("switch_model", [GS108EP, GS108EPP])
def test_capability_gs108ep_epp(switch_model: type[AutodetectedSwitchModel]) -> None:
    """GS108EP/EPP capabilities."""
    m = switch_model()
    assert m.has_vlan_support()
    assert m.has_port_naming()
    assert m.has_password_change()
    assert not m.has_ip_config()


@pytest.mark.parametrize(
    ("title", "switch_model"),
    [("NETGEAR GS108EPP", GS108EPP), ("NETGEAR GS108EP", GS108EP)],
)
def test_autodetect_gs108ep_epp(
    title: str, switch_model: type[AutodetectedSwitchModel]
) -> None:
    """GS108EP and GS108EPP are told apart by the login page title."""
    content = Path("pages/GS108EPP/0/login.cgi").read_text()
    content = re.sub(r"<title>[^<]*</title>", f"<title>{title}</title>", content)
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    with patch("py_netgear_plus.fetcher.requests.request") as mock_request:
        mock_response = Mock()
        mock_response.content = content.encode()
        mock_response.status_code = requests.codes.ok
        mock_request.return_value = mock_response
        connector.autodetect_model()
    assert type(connector.switch_model) is switch_model


def _offline_connector(
    switch_model: type[AutodetectedSwitchModel], sequence: int = 1
) -> NetgearSwitchConnector:
    """Return a connector reading pages from the fixture directory."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.turn_on_offline_mode(f"pages/{switch_model.MODEL_NAME}/{sequence}")
    connector._set_instance_attributes_by_model(switch_model)
    connector._page_parser = create_page_parser(switch_model.MODEL_NAME)
    return connector


@pytest.mark.parametrize(
    ("switch_model", "port", "expected"),
    [
        (
            GS308EP,
            1,
            {
                "status": "delivering_power",
                "power_delivered": "on",
                "class": 4,
                "voltage": 51,
                "current": 119,
                "output_power": 6.1,
                "temperature": 44,
                "fault": "No Error",
            },
        ),
        (
            GS308EP,
            5,
            {
                "status": "searching",
                "power_delivered": "off",
                "class": None,
                "output_power": 0.0,
            },
        ),
        (GS308EP, 7, {"status": "disabled", "power_delivered": "off"}),
        (
            GS308EPP,
            5,
            {"status": "delivering_power", "class": 0, "output_power": 1.5},
        ),
        (
            GS108EPP,
            8,
            {
                "status": "searching",
                "power_delivered": "off",
                "class": None,
                "output_power": 0.0,
                "temperature": 37,
                "fault": "No Error",
            },
        ),
    ],
)
def test_parse_poe_port_status_gs30x(
    switch_model: type[AutodetectedSwitchModel], port: int, expected: dict
) -> None:
    """Test PoE status parsing for the GS30x series."""
    parser = create_page_parser(switch_model.MODEL_NAME)
    response = BaseResponse()
    response.content = Path(
        f"pages/{switch_model.MODEL_NAME}/1/getPoePortStatus.cgi"
    ).read_bytes()
    data = parser.parse_poe_port_status(response)
    for key, value in expected.items():
        assert data[f"port_{port}_poe_{key}"] == value


def test_parse_poe_port_status_gs316epp_ignores_no_reading_sentinel() -> None:
    """
    65535 (0xFFFF, read as 6553.5W) is a firmware placeholder, not real power.

    Confirmed by #87: multiple reporters saw exactly 6553.5W spikes on
    otherwise-steady ports. Starts from the real GS316EPP fixture and swaps
    one genuine "0.0" reading for the sentinel to isolate the behavior.
    """
    parser = create_page_parser("GS316EPP")
    response = BaseResponse()
    content = Path("pages/GS316EPP/0/poePortStatus.html").read_bytes()
    content = content.replace(
        b'OutputPower-text">0.0<', b'OutputPower-text">6553.5<', 1
    )
    response.content = content
    data = parser.parse_poe_port_status(response)
    assert data["port_2_poe_output_power"] == 0.0
    assert data["port_1_poe_output_power"] == 1.6  # unaffected real reading


def test_parse_poe_port_status_ms108eup_telemetry() -> None:
    """MS108EUP exposes voltage, current, temperature, status and fault (#244)."""
    parser = create_page_parser("MS108EUP")
    response = BaseResponse()
    response.content = Path("pages/MS108EUP/0/poePortStatus.html").read_bytes()
    data = parser.parse_poe_port_status(response)
    delivering = [
        n for n in range(1, 9) if data[f"port_{n}_poe_power_delivered"] == "on"
    ]
    assert len(delivering) == 3
    port = delivering[0]
    assert data[f"port_{port}_poe_status"] == "delivering_power"
    assert data[f"port_{port}_poe_voltage"] > 0
    assert data[f"port_{port}_poe_current"] > 0
    assert data[f"port_{port}_poe_output_power"] > 0
    assert data[f"port_{port}_poe_fault"] == "No Error"
    searching = next(n for n in range(1, 9) if n not in delivering)
    assert data[f"port_{searching}_poe_status"] == "searching"
    assert data[f"port_{searching}_poe_voltage"] == 0.0  # genuine zero preserved
    assert data[f"port_{searching}_poe_current"] == 0.0


def test_parse_poe_port_status_ms108eup_malformed_is_none() -> None:
    """Missing or malformed values are reported as None, not zero (#244)."""
    parser = create_page_parser("MS108EUP")
    response = BaseResponse()
    content = Path("pages/MS108EUP/0/poePortStatus.html").read_bytes()
    content = content.replace(b'OutputVoltage-text">0<', b'OutputVoltage-text">--<', 1)
    response.content = content
    data = parser.parse_poe_port_status(response)
    assert data["port_1_poe_voltage"] is None
    assert data["port_2_poe_voltage"] == 0.0


def test_parse_poe_port_config_gs308ep() -> None:
    """Test PoE config parsing for the GS308EP."""
    parser = create_page_parser(GS308EP.MODEL_NAME)
    response = BaseResponse()
    response.content = Path("pages/GS308EP/1/PoEPortConfig.cgi").read_bytes()
    data = parser.parse_poe_port_config(response)
    assert data["port_1_poe_power_active"] == "on"
    assert data["port_7_poe_power_active"] == "off"


def test_get_poe_port_infos_gs308ep() -> None:
    """Test regrouping of PoE config and status per port."""
    connector = _offline_connector(GS308EP)
    connector.sleep_time = 0
    infos = connector.get_poe_port_infos()
    assert list(infos) == list(range(1, 9))
    assert infos[1]["power_active"] == "on"
    assert infos[1]["status"] == "delivering_power"
    assert infos[1]["power_delivered"] == "on"
    assert infos[1]["output_power"] == 6.1
    assert infos[7]["power_active"] == "off"
    assert infos[7]["status"] == "disabled"
    assert not any(key.startswith("port_") for key in infos[1])


def test_get_poe_port_infos_raises_without_poe() -> None:
    """Test that non-PoE models raise NotImplementedError."""
    connector = _offline_connector(GS308E, sequence=0)
    with pytest.raises(NotImplementedError):
        connector.get_poe_port_infos()


def test_get_port_infos_gs308ep() -> None:
    """Test regrouping of port link status, speed and settings."""
    infos = _offline_connector(GS308EP).get_port_infos()
    assert list(infos) == list(range(1, 9))
    assert infos[1]["status"] == "on"
    assert infos[1]["modus_speed"] is True
    assert infos[1]["connection_speed"] == 1000
    assert infos[1]["name"] == "wax610b"
    assert infos[1]["speed"] == 1
    assert infos[5]["status"] == "off"
    assert infos[5]["connection_speed"] == 0


def _make_port_settings_connector() -> NetgearSwitchConnector:
    """Return a GS308EP connector prepared for port-setting write tests."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.switch_model = GS308EP()
    connector._client_hash = "test-hash"
    connector.get_port_settings = Mock(  # type: ignore[method-assign]
        return_value={
            8: {
                "name": "Old name",
                "speed": 1,
                "flow_control": 2,
                "ingress_rate": 1,
                "egress_rate": 1,
            }
        }
    )
    connector._page_fetcher.set_data_from_template = (  # type: ignore[method-assign]
        Mock()
    )
    response = Mock(status_code=requests.codes.ok, content=b"SUCCESS")
    connector._page_fetcher.request = (  # type: ignore[method-assign]
        Mock(return_value=response)
    )
    return connector


def test_set_port_settings_preserves_unspecified_values() -> None:
    """Changing one setting preserves all other current port values."""
    connector = _make_port_settings_connector()

    assert connector.set_port_settings(8, speed=6)

    connector._page_fetcher.request.assert_called_once_with(
        "post",
        "http://192.168.0.1/port_status.cgi",
        {
            "port8": "checked",
            "DESCRIPTION": "Old name",
            "SPEED": "6",
            "FLOW_CONTROL": "2",
            "IngressRate": "1",
            "EgressRate": "1",
            "priority": "0",
        },
    )


def test_set_port_settings_can_disable_port() -> None:
    """The documented disabled-speed value is sent unchanged."""
    connector = _make_port_settings_connector()

    assert connector.set_port_settings(8, speed=PORT_SPEED_DISABLED)

    data = connector._page_fetcher.request.call_args.args[2]
    assert data["SPEED"] == str(PORT_SPEED_DISABLED)


def test_set_port_settings_updates_multiple_values() -> None:
    """The generic writer passes all requested values to the model builder."""
    connector = _make_port_settings_connector()

    assert connector.set_port_settings(
        8,
        name="TESTPORT",
        speed=6,
        flow_control=True,
        ingress_rate=10,
        egress_rate=2,
    )

    data = connector._page_fetcher.request.call_args.args[2]
    assert data == {
        "port8": "checked",
        "DESCRIPTION": "TESTPORT",
        "SPEED": "6",
        "FLOW_CONTROL": "1",
        "IngressRate": "10",
        "EgressRate": "2",
        "priority": "0",
    }


def test_set_port_name_uses_generic_port_settings_writer() -> None:
    """The existing public rename method remains backward compatible."""
    connector = _make_port_settings_connector()
    connector.set_port_settings = Mock(return_value=True)  # type: ignore[method-assign]

    assert connector.set_port_name(8, "TESTPORT")
    connector.set_port_settings.assert_called_once_with(8, name="TESTPORT")


def test_set_port_settings_rejects_unsupported_model() -> None:
    """Models without port-setting templates remain unaffected."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.switch_model = GS316EPP()
    connector._page_fetcher.request = Mock()  # type: ignore[method-assign]

    with pytest.raises(NotImplementedError):
        connector.set_port_settings(1, speed=1)

    connector._page_fetcher.request.assert_not_called()


def test_gs316_switch_port_payload() -> None:
    """Test the GS316 series port enable/disable form (PORT_CTRL_MODE 1/3)."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector._set_instance_attributes_by_model(GS316EPP())
    connector._gambit = "gambit"
    connector.set_cookie("gambitCookie", "gambit")

    response = Mock()
    response.status_code = requests.codes.ok
    response.content = b"SUCCESS"
    with (
        patch(
            "py_netgear_plus.fetcher.requests.request",
            return_value=response,
        ) as mock_request,
        patch(
            "py_netgear_plus.NetgearSwitchConnector.get_switch_infos",
            return_value={},
        ),
    ):
        for state, mode in (("off", 3), ("on", 1)):
            assert connector.switch_port(6, state) is True
            args, kwargs = mock_request.call_args
            assert args == ("post", "http://192.168.0.1/iss/specific/dashboard.html")
            assert kwargs["data"] == {
                "TYPE": "portInfo",
                "PORT_NO": 6,
                "PORT_NAME": "",
                "INGRESS": "NOTSET",
                "EGRESS": "NOTSET",
                "FLOW_CONTROL": "NOTSET",
                "PORT_CTRL_MODE": mode,
                "COLOR1G": "NOTSET",
                "COLOR100M": "NOTSET",
                "FREQUENCY": -1,
                "BRIGHTNESS": "undefined",
                "STATUS": 0,
                "Gambit": "gambit",
            }


@pytest.mark.parametrize(
    ("switch_model", "firmware"),
    [
        (GS105Ev2, "V1.6.0.15"),
        (GS105PE, "V1.6.0.17"),
        (GS305E, "V1.0.0.16"),
    ],
)
def test_switch_metadata_without_bootloader_row(
    switch_model: type[AutodetectedSwitchModel], firmware: str
) -> None:
    """A switch info page without a bootloader row must not fail parsing."""
    content = Path(f"pages/{switch_model.MODEL_NAME}/0/switch_info.cgi").read_text()
    stripped = re.sub(
        r"<tr>\s*<td[^>]*>Bootloader Version</td>.*?</tr>",
        "",
        content,
        flags=re.DOTALL,
    )
    assert "Bootloader Version" not in stripped
    page = Mock()
    page.content = stripped

    metadata = create_page_parser(switch_model.MODEL_NAME).parse_switch_metadata(page)

    assert metadata["switch_bootloader"] == "unknown"
    assert metadata["switch_firmware"] == firmware


if __name__ == "__main__":
    pytest.main()


def test_request_reauths_on_redirect_to_login() -> None:
    """
    A non-200 redirect to a login URL must surface as NotLoggedInError.

    GS30x switches answer an expired session with an HTTP redirect to
    /login.cgi rather than a 200 body. That previously fell through to
    PageNotLoadedError without re-authenticating. Regression test for #179.
    """
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    mock_response = Mock()
    mock_response.status_code = requests.codes.found
    mock_response.headers = {"Location": "http://192.168.0.1/login.cgi"}
    with (
        patch("py_netgear_plus.fetcher.requests.request", return_value=mock_response),
        pytest.raises(NotLoggedInError),
    ):
        connector._page_fetcher.request("get", "http://192.168.0.1/PoEPortConfig.cgi")


def test_request_ignores_non_login_redirect() -> None:
    """A non-200 redirect that is not to a login URL is returned unchanged."""
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    mock_response = Mock()
    mock_response.status_code = requests.codes.found
    mock_response.headers = {"Location": "http://192.168.0.1/index.htm"}
    with patch("py_netgear_plus.fetcher.requests.request", return_value=mock_response):
        result = connector._page_fetcher.request(
            "get", "http://192.168.0.1/PoEPortConfig.cgi"
        )
    assert result.status_code == requests.codes.found


def test_updated_switch_data_includes_crc_errors_for_all_ports() -> None:
    """
    _updated_switch_data() must report crc_errors for every port.

    The crc_errors assignment previously sat outside the per-port loop, so
    only the last port's counter ended up in the result. Regression test
    for #240.
    """
    connector = NetgearSwitchConnector(host="192.168.0.1", password="password")
    connector.ports = 3
    current_data = {"sum_port_crc_errors": 0}
    for port_number in range(1, connector.ports + 1):
        for key in (
            "traffic_rx",
            "traffic_tx",
            "speed_rx",
            "speed_tx",
            "speed_io",
            "sum_rx",
            "sum_tx",
        ):
            current_data[f"port_{port_number}_{key}"] = 0
        current_data[f"port_{port_number}_crc_errors"] = port_number
    current_data["sum_port_traffic_rx"] = 0
    current_data["sum_port_traffic_tx"] = 0
    current_data["sum_port_speed_rx"] = 0
    current_data["sum_port_speed_tx"] = 0
    current_data["sum_port_speed_io"] = 0

    switch_data = connector._updated_switch_data(current_data)

    assert switch_data["port_1_crc_errors"] == 1
    assert switch_data["port_2_crc_errors"] == 2
    assert switch_data["port_3_crc_errors"] == 3


def test_has_api_v2_gs308e_bootloader_v1_00_01() -> None:
    """
    GS308E switches on Bootloader V1.00.01 use the v2 port-status API.

    Regression test for #251: bootloader V1.00.01 was missing from
    API_V2_CHECKS, so has_api_v2() returned False and port polling failed.
    """
    from py_netgear_plus.parsers import create_page_parser  # noqa: PLC0415

    parser = create_page_parser("GS308E")
    parser._switch_firmware = "V1.00.11EN"
    parser._switch_bootloader = "V1.00.01"
    assert parser.has_api_v2()


def test_has_api_v2_hidden_bootloader_any_firmware() -> None:
    """A hidden bootloader (V0.00.00) implies the v2 API, whatever the firmware."""
    parser = create_page_parser("GS108Ev3")
    parser._switch_firmware = "V2.06.99XX"
    parser._switch_bootloader = "V0.00.00"
    assert parser.has_api_v2()


def test_gs108ev4_parse_port_statistics_combines_high_low_words() -> None:
    """
    GS108Ev4/GS308Ev4 counters span two hidden inputs (high/low 32-bit words).

    Regression test for #239: only the low word was read, so counters wrapped
    at 4 GiB. Port 1 and port 3 in this fixture have non-zero high words.
    """
    from py_netgear_plus.parsers import create_page_parser  # noqa: PLC0415

    parser = create_page_parser("GS108Ev4")
    page = Mock()
    page.content = Path("pages/GS108Ev4/0/portStatistics.cgi").read_bytes()
    stats = parser.parse_port_statistics(page, 8)

    assert stats["sum_rx"][0] == 0 * 2**32 + 3209364709
    assert stats["sum_tx"][0] == 25 * 2**32 + 643134044
    assert stats["sum_rx"][2] == 25 * 2**32 + 3612063124
    assert stats["sum_tx"][2] == 2 * 2**32 + 4231787528


def test_gs108pev3_parse_client_hash_reads_hash_field() -> None:
    """GS108PEv3's switch_info.htm fixture (firmware V2.06.24GR) has 'hash'."""
    from py_netgear_plus.parsers import create_page_parser  # noqa: PLC0415

    parser = create_page_parser("GS108PEv3")
    page = Mock()
    page.content = Path("pages/GS108PEv3/0/switch_info.htm").read_bytes()
    assert parser.parse_client_hash(page) == "67c16d682f8b7a5e5449fd3993ced364"


def test_gs108pev3_parse_client_hash_falls_back_to_rand_field() -> None:
    """
    Some GS108PEv3 firmware builds (EN, #215) serve 'rand' instead of 'hash'.

    Regression test for #215: parse_client_hash looked only for name="hash",
    which does not exist on this firmware's switch_info.htm, so login failed
    with "XPath //input[@name="hash"] not found." Falls back to 'rand'
    without breaking the firmware variant that does have 'hash' (see the
    test above, using the existing GR-firmware fixture).
    """
    from py_netgear_plus.parsers import create_page_parser  # noqa: PLC0415

    parser = create_page_parser("GS108PEv3")
    page = Mock()
    page.content = (
        b"<html><body><form>"
        b"<input type='hidden' name='rand' id='rand' value='1735414426'>"
        b"</form></body></html>"
    )
    assert parser.parse_client_hash(page) == "1735414426"


def test_gs116ev2_has_switch_port_templates() -> None:
    """
    GS116Ev2 must define SWITCH_PORT_TEMPLATES to allow port on/off.

    Regression test for #225: GS116Ev2 inherited the base class's empty
    SWITCH_PORT_TEMPLATES, so switch_port() raised NotImplementedError("No
    switch port templates found."). Now inherited from JGSxxxSeries (same
    firmware family); still a best-effort fix for GS116Ev2 specifically,
    pending a real page capture for that model.
    """
    from py_netgear_plus.models import GS116Ev2  # noqa: PLC0415

    model = GS116Ev2()
    assert model.SWITCH_PORT_TEMPLATES
    assert (
        model.SWITCH_PORT_TEMPLATES[0]["url"] == "http://{ip}/config/status_status.htm"
    )
    data = model.get_switch_port_data(1, "on")
    assert data["port"] == "1"
    assert data["speed"] == "1"
    data_off = model.get_switch_port_data(1, "off")
    assert data_off["speed"] == "0"


def test_jgs516pe_and_jgs524pe_have_switch_port_templates() -> None:
    """
    JGS516PE and JGS524PE share the JGSxxxSeries port-switch form.

    Unlike GS116Ev2, this is backed by real page captures: both models'
    status_status.htm fixtures (pages/JGS516PE, pages/JGS524PE) use the
    identical submitForm()/createSubmitForm('sysStatus', ...) JS, with the
    same speed/flow/description/port hidden fields, as JGS524Ev2's own
    fixture - confirming the shared JGSxxxSeries implementation applies to
    them too, not just GS116Ev2's unverified guess.
    """
    from py_netgear_plus.models import JGS516PE, JGS524PE  # noqa: PLC0415

    for model_cls in (JGS516PE, JGS524PE):
        model = model_cls()
        assert model.SWITCH_PORT_TEMPLATES
        assert (
            model.SWITCH_PORT_TEMPLATES[0]["url"]
            == "http://{ip}/config/status_status.htm"
        )
        data = model.get_switch_port_data(5, "on")
        assert data["port"] == "5"
        assert data["speed"] == "1"
