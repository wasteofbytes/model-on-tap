import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from chat import chat, parse_args


class ChatTests(unittest.TestCase):
    def test_invalid_args(self):
        for argv in ([], ["--model", "../model"], ["--model", "m", "--top-p", "nan"],
                     ["--model", "m", "--max-tokens", "16384"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse_args(argv)

    def test_stream_and_rejected_turn(self):
        args = parse_args(["--model", "org/model", "--temperature", "0.5", "--system-prompt", "brief"])
        turns = []

        def stream(messages, sampling):
            turns.append(messages)
            self.assertEqual(sampling, dict(temperature=0.5, top_p=1.0, frequency_penalty=0.0,
                                            presence_penalty=0.0, max_tokens=4096))
            if messages[-1]["content"] == "long":
                yield "context_error", "Context limit exceeded."
            else:
                yield "text", "Hello"
                yield "text", " there"

        out = io.StringIO()
        with patch("builtins.input", side_effect=["", "first", "long", "last", "/exit"]), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            chat(args, stream)
        self.assertIn("Assistant> Hello there", out.getvalue())
        self.assertEqual([msg["content"] for msg in turns[-1]], ["brief", "first", "Hello there", "last"])
        self.assertEqual(len(turns), 3)


if __name__ == "__main__":
    unittest.main()
