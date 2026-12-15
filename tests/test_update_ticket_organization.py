"""Tests for moving a ticket to another organization with zammad_update_ticket."""

from unittest.mock import Mock, patch

import pytest
from pydantic import ValidationError

from mcp_zammad.client import ZammadClient
from mcp_zammad.models import TicketUpdateParams
from mcp_zammad.server import ZammadMCPServer


def _ticket_payload(organization_id: int | None) -> dict:
    """Build a minimal Zammad ticket JSON payload."""
    return {
        "id": 123,
        "number": "65003",
        "title": "Backup window expired",
        "group_id": 1,
        "state_id": 1,
        "priority_id": 2,
        "customer_id": 1,
        "organization_id": organization_id,
        "created_by_id": 1,
        "updated_by_id": 1,
        "created_at": "2024-01-01T00:00:00Z",
        "updated_at": "2024-01-01T00:00:00Z",
        "state": {"id": 1, "name": "open", "state_type_id": 2},
        "priority": {"id": 2, "name": "2 normal"},
        "group": {"id": 1, "name": "Support"},
        "customer": {"id": 1, "email": "customer@example.com"},
    }


@pytest.fixture
def ticket_tools(decorator_capturer):
    """Provide captured ticket tools bound to a controlled client double."""
    server_inst = ZammadMCPServer()
    server_inst.client = Mock()
    tools, capture_tool = decorator_capturer(server_inst.mcp.tool)
    server_inst.mcp.tool = capture_tool  # type: ignore[method-assign, assignment]
    server_inst.get_client = lambda: server_inst.client  # type: ignore[method-assign, assignment, return-value]
    server_inst._setup_tools()
    return tools, server_inst.client


def test_update_ticket_tool_forwards_organization_id(ticket_tools):
    tools, client = ticket_tools
    client.update_ticket.return_value = _ticket_payload(organization_id=45)

    params = TicketUpdateParams(ticket_id=123, organization_id=45)
    result = tools["zammad_update_ticket"](**params.model_dump())

    client.update_ticket.assert_called_once_with(ticket_id=123, organization_id=45)
    assert result.model_dump()["organization_id"] == 45


def test_update_ticket_tool_fails_when_zammad_keeps_another_organization(ticket_tools):
    tools, client = ticket_tools
    client.update_ticket.return_value = _ticket_payload(organization_id=7)

    params = TicketUpdateParams(ticket_id=123, organization_id=45)
    with pytest.raises(ValueError, match="kept organization 7 instead of 45"):
        tools["zammad_update_ticket"](**params.model_dump())


def test_update_ticket_tool_fails_when_zammad_clears_the_organization(ticket_tools):
    tools, client = ticket_tools
    client.update_ticket.return_value = _ticket_payload(organization_id=None)

    params = TicketUpdateParams(ticket_id=123, organization_id=45)
    with pytest.raises(ValueError, match="kept organization None instead of 45"):
        tools["zammad_update_ticket"](**params.model_dump())


def test_update_ticket_tool_skips_organization_check_when_not_requested(ticket_tools):
    tools, client = ticket_tools
    client.update_ticket.return_value = _ticket_payload(organization_id=7)

    params = TicketUpdateParams(ticket_id=123, state="open")
    result = tools["zammad_update_ticket"](**params.model_dump())

    client.update_ticket.assert_called_once_with(ticket_id=123, state="open")
    assert result.model_dump()["organization_id"] == 7


@pytest.mark.parametrize("organization_id", [0, -3])
def test_update_params_reject_non_positive_organization_id(organization_id):
    with pytest.raises(ValidationError):
        TicketUpdateParams(ticket_id=123, organization_id=organization_id)


def test_update_params_reject_organization_id_in_custom_fields():
    with pytest.raises(ValidationError, match="built-in field"):
        TicketUpdateParams(ticket_id=123, custom_fields={"organization_id": 45})


@patch("mcp_zammad.client.ZammadAPI")
def test_client_update_ticket_sends_organization_id(mock_zammad_api):
    mock_instance = Mock()
    mock_instance.ticket.update.return_value = _ticket_payload(organization_id=45)
    mock_zammad_api.return_value = mock_instance
    client = ZammadClient(url="https://test.zammad.com/api/v1", http_token="test-token")

    client.update_ticket(123, organization_id=45)

    mock_instance.ticket.update.assert_called_once_with(123, {"organization_id": 45})


@patch("mcp_zammad.client.ZammadAPI")
def test_client_update_ticket_omits_organization_id_when_not_given(mock_zammad_api):
    mock_instance = Mock()
    mock_instance.ticket.update.return_value = _ticket_payload(organization_id=None)
    mock_zammad_api.return_value = mock_instance
    client = ZammadClient(url="https://test.zammad.com/api/v1", http_token="test-token")

    client.update_ticket(123, title="Renamed")

    assert "organization_id" not in mock_instance.ticket.update.call_args[0][1]
