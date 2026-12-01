import importlib.util
import io
import json
from pathlib import Path
import socket
import unittest
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/run_with_doh.py"
SPEC = importlib.util.spec_from_file_location("doh_runner", SCRIPT)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class DnsOverHttpsTests(unittest.TestCase):
    def test_literal_ip_does_not_make_dns_request(self):
        original = Mock(return_value=["direct"])
        opener = Mock()
        with patch.object(socket, "getaddrinfo", original), patch.object(runner.urllib.request, "build_opener", return_value=opener):
            runner.install_doh()
            self.assertEqual(socket.getaddrinfo("127.0.0.1", 80), ["direct"])
        opener.open.assert_not_called()

    def test_dns_answers_are_cached_and_only_ipv4_records_are_used(self):
        response = {"Status": 0, "Answer": [
            {"type": 5, "TTL": 60, "data": "cdn.example.org"},
            {"type": 1, "TTL": 60, "data": "192.0.2.1"},
        ]}
        opener = Mock()
        opener.open.return_value = io.BytesIO(json.dumps(response).encode())
        original = Mock(return_value=["resolved"])
        with patch.object(socket, "getaddrinfo", original), patch.object(runner.urllib.request, "build_opener", return_value=opener):
            runner.install_doh()
            self.assertEqual(socket.getaddrinfo("example.org", 443), ["resolved"])
            self.assertEqual(socket.getaddrinfo("example.org", 443), ["resolved"])
        self.assertEqual(opener.open.call_count, 1)
        request = opener.open.call_args.args[0]
        self.assertTrue(request.full_url.startswith("https://cloudflare-dns.com/"))
        self.assertEqual(original.call_args.args[0], "192.0.2.1")

    def test_dns_failure_is_not_reported_as_a_valid_address(self):
        opener = Mock()
        opener.open.return_value = io.BytesIO(b'{"Status":3}')
        with patch.object(socket, "getaddrinfo"), patch.object(runner.urllib.request, "build_opener", return_value=opener):
            runner.install_doh()
            with self.assertRaises(socket.gaierror):
                socket.getaddrinfo("missing.example", 443)


if __name__ == "__main__":
    unittest.main()
