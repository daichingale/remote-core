"""Build and parse the invitation for a direct connection."""

import ipaddress
import re
from dataclasses import dataclass, field


NETWORKS = tuple(map(ipaddress.ip_network, (
    '127.0.0.0/8', '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16',
)))
PAIRING = re.compile(r'([0-9a-fA-F]{32})\.([0-9a-fA-F]{64})')
ENDPOINT = re.compile(r'([0-9.]{7,15}):([0-9]{1,5})')


@dataclass(frozen=True)
class Invitation:
    address: str
    port: int
    ticket: bytes = field(repr=False)
    fingerprint: str = field(repr=False)


def lan_address(value: str) -> str:
    error = 'ループバックまたはプライベートIPv4アドレスを指定してください。'
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError:
        raise ValueError(error) from None
    if not any(address in network for network in NETWORKS):
        raise ValueError(error)
    return str(address)


def parse_pairing(text: str, fallback_address: str, fallback_port: int) -> Invitation:
    if len(text) > 160:
        raise ValueError('Invalid invitation length')
    address, port = fallback_address, fallback_port
    code = text.strip()
    if code.startswith('RC1 '):
        endpoint, _, code = code[4:].partition(' ')
        match = ENDPOINT.fullmatch(endpoint)
        if not match:
            raise ValueError('Invalid invitation endpoint')
        address, port_text = match.groups()
        port = int(port_text)
    match = PAIRING.fullmatch(code)
    if not match or type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError('Invalid invitation code or port')
    ticket, fingerprint = match.groups()
    return Invitation(lan_address(address), port, ticket.lower().encode('ascii'), fingerprint.lower())


def create_invitation(address: str, port: int, ticket: str, fingerprint: str) -> str:
    pairing = parse_pairing(f'{ticket}.{fingerprint}', address, port)
    return f'RC1 {pairing.address}:{pairing.port} {pairing.ticket.decode("ascii")}.{pairing.fingerprint}'
