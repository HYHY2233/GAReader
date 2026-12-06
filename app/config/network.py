"""Explicit single-interface LAN opt-in; loopback remains the default."""
from ipaddress import IPv4Address, IPv4Network

def lan_address(config):
    value = config.get('lan_address')
    if value in (None, ''): return None
    try: address = IPv4Address(value)
    except (ValueError, TypeError): raise ValueError('lan_address must be an RFC1918 IPv4 address.')
    if not any(address in IPv4Network(net) for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError('lan_address must be an RFC1918 IPv4 address.')
    return str(address)
