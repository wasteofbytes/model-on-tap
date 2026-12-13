import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from serve import session_routes


class SessionRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_chat_route(self):
        class Response:
            def __init__(self, status_code):
                self.status_code = status_code

        next_handler = AsyncMock(return_value=Response(200))
        with patch.dict("sys.modules", {"starlette.responses": SimpleNamespace(Response=Response)}), \
                patch.dict(os.environ, {"VLLM_API_KEY": "session-key"}):
            for path, key, status in (
                ("/v1/chat/completions", "session-key", 200),
                ("/v1/chat/completions", "invalid", 401),
                ("/other", "session-key", 404),
            ):
                request = SimpleNamespace(url=SimpleNamespace(path=path),
                                          headers={"authorization": "Bearer " + key})
                response = await session_routes(request, next_handler)
                self.assertEqual(response.status_code, status)
        next_handler.assert_awaited_once()
