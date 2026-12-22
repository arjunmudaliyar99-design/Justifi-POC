"""Offline test: a network with broken IPv6 must not delay every request."""
import socket

from app import ipv4_first


def test_ipv4_addresses_are_tried_first_and_ipv6_is_kept():
    six, four = (socket.AF_INET6, 1, 6, "", ("::1", 443)), (socket.AF_INET, 1, 6, "", ("1.2.3.4", 443))
    assert ipv4_first(lambda *a, **k: [six, four])("x", 443) == [four, six]
