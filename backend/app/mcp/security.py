import ipaddress, socket
from urllib.parse import urlparse

def validate_mcp_endpoint(endpoint: str):
    parsed = urlparse(endpoint)
    if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("MCP endpoint must use HTTPS (HTTP is allowed only for localhost)")
    host = parsed.hostname
    if not host or host in {"169.254.169.254", "metadata.google.internal"}:
        raise ValueError("MCP endpoint host is not allowed")
    try:
        addresses = {x[4][0] for x in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))}
        for address in addresses:
            ip = ipaddress.ip_address(address)
            if not ip.is_global and host not in {"localhost", "127.0.0.1"}:
                raise ValueError("MCP endpoint resolves to a non-public IP")
    except socket.gaierror as exc:
        raise ValueError("MCP endpoint DNS resolution failed") from exc
    return endpoint
