"""Explicit application-scoped IPv4 routing with normal HTTPS verification."""
import http.client
import socket
from urllib.request import HTTPSHandler


def connect_ipv4(address,timeout=socket._GLOBAL_DEFAULT_TIMEOUT,source_address=None):
    host,port=address;error=None
    for family,kind,proto,_,target in socket.getaddrinfo(host,port,socket.AF_INET,socket.SOCK_STREAM):
        sock=socket.socket(family,kind,proto)
        try:
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:sock.settimeout(timeout)
            if source_address:sock.bind(source_address)
            sock.connect(target);return sock
        except OSError as exc:error=exc;sock.close()
    if error is not None:raise error
    raise OSError('No IPv4 address available')


class IPv4HTTPSConnection(http.client.HTTPSConnection):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        # Host/SNI and the default verified TLS context are unchanged.
        self._create_connection=connect_ipv4


class IPv4HTTPSHandler(HTTPSHandler):
    def https_open(self,request):
        return self.do_open(IPv4HTTPSConnection,request,context=self._context)
