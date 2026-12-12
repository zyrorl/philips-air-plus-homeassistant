"""Shared fixtures for the Home Assistant tests."""
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.philips_airplus.config_flow import PhilipsAirplusConfigFlow


@pytest.fixture(autouse=True)
def bare_flow_entries():
    """Flows built without a running Home Assistant have no config entries yet."""
    with patch.object(PhilipsAirplusConfigFlow, "_async_current_entries", return_value=[]), \
         patch.object(PhilipsAirplusConfigFlow, "async_set_unique_id", AsyncMock()), \
         patch.object(PhilipsAirplusConfigFlow, "_abort_if_unique_id_configured"):
        yield
