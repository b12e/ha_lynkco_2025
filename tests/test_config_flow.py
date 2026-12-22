"""Tests for the login flow: the first setup and the re-authentication after an expired session."""

import json
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lynkco.const import CONF_ACCESS_TOKEN, CONF_DEVICE_ID, CONF_REFRESH_TOKEN, DOMAIN

EMAIL = "user@example.com"


@pytest.fixture
def entry(hass: HomeAssistant, make_token: Callable) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=EMAIL,
        title=f"Lynk & Co ({EMAIL})",
        data={
            CONF_ACCESS_TOKEN: make_token({"email": EMAIL}),
            CONF_REFRESH_TOKEN: "refresh-token",
            CONF_DEVICE_ID: "device-id",
        },
    )
    entry.add_to_hass(hass)
    return entry


def assert_shows_the_login_link(result: dict) -> None:
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth_url"
    assert result["description_placeholders"]["auth_url"].startswith("https://")


async def test_setup_shows_the_login_link_and_then_asks_for_the_redirect(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert_shows_the_login_link(result)

    # Next is pressed; the page has no fields, so an empty input comes back
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "paste_redirect"


async def test_reauth_opened_from_repairs_shows_the_login_link(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    # Home Assistant starts this flow itself; the user only sees it once they
    # open it, which runs the current step again without input (issue 80)
    started = await entry.start_reauth_flow(hass)
    link = started["description_placeholders"]["auth_url"]

    opened = await hass.config_entries.flow.async_configure(started["flow_id"])
    assert_shows_the_login_link(opened)
    # The same link as before: its code challenge belongs to this flow
    assert opened["description_placeholders"]["auth_url"] == link

    result = await hass.config_entries.flow.async_configure(started["flow_id"], {})
    assert result["step_id"] == "paste_redirect"

    # Opening it again at this point stays on the paste page, which has to offer
    # the link too: this flow lives until Home Assistant restarts (issue 87)
    reopened = await hass.config_entries.flow.async_configure(started["flow_id"])
    assert reopened["step_id"] == "paste_redirect"
    assert reopened["description_placeholders"]["auth_url"] == link


async def test_refused_code_keeps_the_login_link_on_the_paste_page(hass: HomeAssistant) -> None:
    started = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    link = started["description_placeholders"]["auth_url"]
    await hass.config_entries.flow.async_configure(started["flow_id"], {})

    with patch("custom_components.lynkco.config_flow.LynkCoAPI.exchange_code", return_value=None):
        result = await hass.config_entries.flow.async_configure(
            started["flow_id"], {"redirect_url": "msauth://prefix?code=expired"}
        )
    assert result["step_id"] == "paste_redirect"
    assert result["errors"] == {"redirect_url": "exchange_failed"}
    assert result["description_placeholders"]["auth_url"] == link


def test_both_login_pages_show_the_link_in_every_language() -> None:
    component = Path(__file__).parent.parent / "custom_components" / DOMAIN
    files = [component / "strings.json", *(component / "translations").glob("*.json")]
    assert len(files) > 1
    for file in files:
        steps = json.loads(file.read_text(encoding="utf-8"))["config"]["step"]
        for step in ("auth_url", "paste_redirect"):
            assert "{auth_url}" in steps[step]["description"], f"{file.name}: {step}"
