"""One explicit HTTPS entrance; no wildcard hosts or proxy trust from the LAN."""
import json
import re

_HOST = re.compile(r'(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\Z')


def load_public_host(path):
    if not path.exists():
        return None
    config = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(config, dict) or set(config) != {'host'}:
        raise ValueError('public-entrance.json requires exactly one host.')
    host = config['host']
    if not isinstance(host, str) or not _HOST.fullmatch(host):
        raise ValueError('Public host must be a lowercase DNS name without scheme, port or wildcard.')
    return host
