import pytest
from app.mcp.policy import authorize_tool
from app.mcp.security import validate_mcp_endpoint

def test_low_risk_tool_is_allowed_without_approval():
    policy = authorize_tool("low", ["user"])
    assert policy.risk_level == "L1"
    assert policy.requires_approval is False

def test_high_risk_tool_requires_approval():
    policy = authorize_tool("send", ["user"])
    assert policy.risk_level == "L3"
    assert policy.requires_approval is True

def test_payment_requires_admin():
    with pytest.raises(PermissionError):
        authorize_tool("payment", ["user"])
    assert authorize_tool("payment", ["admin"]).requires_approval is True

def test_unknown_action_fails_closed():
    with pytest.raises(PermissionError):
        authorize_tool("arbitrary_unknown_action", ["user"])

def test_remote_http_mcp_endpoint_is_rejected():
    with pytest.raises(ValueError):
        validate_mcp_endpoint("http://example.com/mcp")

def test_localhost_http_mcp_endpoint_is_allowed():
    assert validate_mcp_endpoint("http://localhost:8081/mcp").startswith("http://localhost")


def test_private_network_mcp_endpoint_is_rejected():
    with pytest.raises(ValueError):
        validate_mcp_endpoint("https://10.0.0.8/mcp")
