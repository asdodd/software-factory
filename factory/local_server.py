"""A web server on this computer that starts at once.

Python's own one first looks up the name of its address, and some Macs take 35 seconds to answer that.
"""

import socketserver
from http.server import ThreadingHTTPServer


class LocalServer(ThreadingHTTPServer):
    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, self.server_port = self.server_address[:2]
        self.server_name = str(host)
