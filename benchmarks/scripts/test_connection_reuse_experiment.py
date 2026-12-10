import unittest

from connection_reuse_experiment import persistent_request, valid_transcription_response
from pipeline_connection_reuse_experiment import valid_cleanup_response


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self.body = body
        self.reads = 0

    def read(self, size):
        self.reads += 1
        if self.reads == 1:
            return self.body
        return b""


class FakeConnection:
    def __init__(self, response):
        self.sock = object()
        self.response = response
        self.request_args = None

    def request(self, *args, **kwargs):
        self.request_args = (args, kwargs)

    def getresponse(self):
        return self.response


class ConnectionReuseTests(unittest.TestCase):
    def test_valid_transcription_json(self):
        self.assertTrue(valid_transcription_response(b'{"text":"ok"}'))

    def test_malformed_and_missing_text_are_rejected(self):
        self.assertFalse(valid_transcription_response(b"not-json"))
        self.assertFalse(valid_transcription_response(b'{"language":"en"}'))

    def test_cleanup_response_shape(self):
        self.assertTrue(valid_cleanup_response(b'{"choices":[{"message":{"content":"ok"}}]}'))
        self.assertFalse(valid_cleanup_response(b"not-json"))
        self.assertFalse(valid_cleanup_response(b'{"choices":[]}'))

    def test_persistent_request_drains_response_and_verifies_same_socket(self):
        conn = FakeConnection(FakeResponse(200, b'{"text":"private"}'))
        result = persistent_request(conn, b"request", "boundary", "test-key")
        self.assertTrue(result["connection_reused"])
        self.assertTrue(result["response_valid"])
        self.assertEqual(result["request_bytes"], len(b"request"))
        self.assertEqual(conn.request_args[0][0], "POST")

    def test_http_error_is_returned_without_treating_body_as_transcript(self):
        conn = FakeConnection(FakeResponse(429, b'{"error":"rate limit"}'))
        result = persistent_request(conn, b"request", "boundary", "test-key")
        self.assertEqual(result["http_status"], 429)
        self.assertIsNone(result["response_valid"])


if __name__ == "__main__":
    unittest.main()
