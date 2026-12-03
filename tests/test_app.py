import csv
import http.client
import io
import json
import threading
import unittest

from app import create_server
from detector.csv_io import MAX_BYTES, MAX_RECORDS, read_flows
from detector.features import FEATURES


class CSVTests(unittest.TestCase):
    def test_bom_semicolon_reordered_columns_and_extra_field(self):
        names = ["comment", *reversed(FEATURES)]
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(names)
        writer.writerow(["точка; с запятой", *range(1, len(FEATURES) + 1)])
        [(line, values)] = read_flows(stream.getvalue().encode("utf-8-sig"))
        self.assertEqual(line, 2)
        self.assertEqual(values["flow_duration"], 6)
        self.assertEqual(values["flow_iat.avg"], 1)

    def test_invalid_upload_gives_diagnostic(self):
        header = ",".join(FEATURES).encode()
        row = b"1,2,3,4,5,6"
        cases = [
            (b"", "пуст"), (header, "одна запись"), (b"x,y\n1,2", "столбцы"),
            (header + b"," + FEATURES[0].encode(), "повторяются"),
            (header + b"\n" + row + b"\n0,1", "Строка 3"),
            (header + b"\n1,2,3,4,5,nan", "flow_iat.avg"),
            (b"\xff", "UTF-8"), (header + b'\n"1,2', "структура CSV"),
            (header + (b"\n" + row) * (MAX_RECORDS + 1), str(MAX_RECORDS)),
        ]
        for data, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                read_flows(data)


class ApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_interface_and_live_status(self):
        for path in ("/", "/style.css", "/app.js"):
            status, body = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertTrue(body)
        status, body = self.request("GET", "/api/status")
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["warmup"], 30)
        self.assertIsInstance(result["adapters"], list)
        self.assertIsInstance(result["events"], list)

    def test_external_data_cannot_be_submitted(self):
        for path in ("/api/analyze", "/api/status"):
            self.assertEqual(self.request("POST", path, b"x", {"Content-Type": "text/csv"})[0], 405)
        for path in ("/api/example", "/api/metrics", "/models/detector.json"):
            self.assertEqual(self.request("GET", path)[0], 404)

    def test_only_local_page_can_read(self):
        for headers in ({"Origin": "https://example.org"}, {"Host": "example.org"}):
            self.assertEqual(self.request("GET", "/api/status", headers=headers)[0], 403)
