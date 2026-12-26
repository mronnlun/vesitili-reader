"""Setup, options and signing in again."""

from datetime import date

from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import CUSTOMER, PLACE

NUMBERS = {"customer_number": f" {CUSTOMER} ", "place_number": PLACE}


async def start(hass, **changes):
    result = await hass.config_entries.flow.async_init("vesitili", context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], NUMBERS | {"import_history": False} | changes
    )
    await hass.async_block_till_done()
    return result


async def test_setup(ha, portal):
    portal.fill(date.today(), [1.0])
    result = await start(ha, import_history=True)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert PLACE not in result["title"]
    assert result["result"].unique_id == PLACE
    assert result["data"] == {"customer_number": CUSTOMER, "place_number": PLACE}
    assert result["options"] == {"import_history": True}


async def test_same_place_twice(ha, portal):
    MockConfigEntry(domain="vesitili", unique_id=PLACE).add_to_hass(ha)
    result = await start(ha)
    assert result["reason"] == "already_configured"


async def test_errors_then_success(ha, portal):
    result = await start(ha, place_number="9")
    assert result["errors"] == {"base": "invalid_auth"}

    async def again():
        answer = await ha.config_entries.flow.async_configure(
            result["flow_id"], NUMBERS | {"import_history": False}
        )
        await ha.async_block_till_done()
        return answer

    portal.fail_with = 503
    assert (await again())["errors"] == {"base": "cannot_connect"}
    portal.fail_with = None
    portal.remote = False
    assert (await again())["errors"] == {"base": "no_remote_meter"}
    portal.remote = True
    portal.fill(date.today(), [1.0])
    assert (await again())["type"] is FlowResultType.CREATE_ENTRY


async def test_sign_in_again_with_new_customer_number(ha, portal):
    entry = MockConfigEntry(
        domain="vesitili", unique_id=PLACE, data={"customer_number": "1", "place_number": PLACE}
    )
    entry.add_to_hass(ha)
    result = await entry.start_reauth_flow(ha)
    result = await ha.config_entries.flow.async_configure(result["flow_id"], {"customer_number": "2"})
    assert result["errors"] == {"base": "invalid_auth"}
    result = await ha.config_entries.flow.async_configure(result["flow_id"], {"customer_number": CUSTOMER})
    await ha.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data == {"customer_number": CUSTOMER, "place_number": PLACE}
