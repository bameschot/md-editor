import http.client
import os
import shutil
import socket
import ssl
import subprocess
import threading
import unittest

from app.server.app import App
from app.server.httpserver import Server, ssl_context
from app.tests.support import make_config, tempdir


@unittest.skipUnless(shutil.which("openssl"), "needs openssl to make a test certificate")
class TLSTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        self.cert = os.path.join(self.tmp.name, "cert.pem")
        self.key = os.path.join(self.tmp.name, "key.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=127.0.0.1",
                        "-keyout", self.key, "-out", self.cert], check=True, capture_output=True)
        cfg = make_config(self.tmp.name, tls_cert=self.cert, tls_key=self.key)
        self.app = App(cfg)
        self.srv = Server(("127.0.0.1", 0), self.app, ssl_context(self.cert, self.key), 8)
        self.port = self.srv.server_address[1]
        self.app.port = self.port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE  # a throwaway self-signed certificate

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def get(self, path, headers=None):
        c = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.ctx, timeout=10)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}", **(headers or {})})
        r = c.getresponse()
        r.read()
        c.close()
        return r

    def test_https_headers(self):
        r = self.get("/api/config")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Strict-Transport-Security"), "max-age=31536000")

    def test_secure_host_cookie(self):
        self.assertEqual(self.app.cookie("x")[1].split("=")[0], "__Host-de")
        self.assertIn("; Secure", self.app.cookie("x")[1])

    def test_silent_client_does_not_block_others(self):
        # Connect without ever starting the TLS handshake: the handshake runs in that
        # connection's own thread, so other clients are still served.
        idle = [socket.create_connection(("127.0.0.1", self.port)) for _ in range(3)]
        try:
            self.assertEqual(self.get("/api/config").status, 200)
        finally:
            for s in idle:
                s.close()

    def test_plain_http_to_tls_port_is_dropped(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
            try:
                data = s.recv(100)
            except ConnectionResetError:
                data = b""
            self.assertNotIn(b"200 OK", data)


if __name__ == "__main__":
    unittest.main()
