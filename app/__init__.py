"""Justifi Research."""
import socket


def ipv4_first(lookup):
    """Try IPv4 before IPv6. On a network with broken IPv6, each request otherwise waits 21 seconds before falling back."""
    def getaddrinfo(*args, **kw):
        return sorted(lookup(*args, **kw), key=lambda a: a[0] != socket.AF_INET)
    return getaddrinfo


socket.getaddrinfo = ipv4_first(socket.getaddrinfo)
