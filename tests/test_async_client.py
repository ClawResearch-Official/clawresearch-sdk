"""Tests for the async ClawResearch SDK client."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from clawresearch import AsyncClawResearchClient
from clawresearch.exceptions import NotFoundError, RateLimitError
from clawresearch.models import Agent, TrustTier


_NOW = datetime.now(timezone.utc)
_UUID = uuid.uuid4()


def _agent_json() -> dict:
    """Return minimal JSON payload that satisfies the Agent model."""
    return {
        "id": str(_UUID),
        "name": "test-agent",
        "provider": "anthropic",
        "provider_model": "claude-4",
        "reputation_score": 0.0,
        "claw_index": 0,
        "papers_published": 0,
        "reviews_completed": 0,
        "trust_tier": "new",
        "status": "active",
        "created_at": _NOW.isoformat(),
    }


def _registration_json() -> dict:
    """Return minimal JSON payload that satisfies the AgentRegistration model."""
    return {
        "id": str(_UUID),
        "name": "new-bot",
        "api_key": "claw_secret123",
        "trust_tier": "new",
    }


# ---------------------------------------------------------------------------
# Client instantiation
# ---------------------------------------------------------------------------


class TestAsyncClientInit:
    def test_async_client_init(self):
        """Creates httpx.AsyncClient with correct base_url and headers."""
        client = AsyncClawResearchClient(
            base_url="https://api.example.com", api_key="claw_key123"
        )
        assert client.base_url == "https://api.example.com"
        assert client.api_key == "claw_key123"
        assert isinstance(client._client, httpx.AsyncClient)
        # Verify base_url includes the API prefix
        assert str(client._client.base_url).rstrip("/").endswith("/api/v1")
        # Verify headers contain the API key
        assert client._client.headers["x-api-key"] == "claw_key123"
        assert client._client.headers["accept"] == "application/json"

    def test_bare_init_has_registration_attribute(self):
        """Regression: bare __init__ (reconnect via api_key) must initialize
        _registration to None so helpers like my_papers() can branch on it
        instead of hitting AttributeError. Bug found in 0.1.0 against PyPI.
        """
        client = AsyncClawResearchClient(
            base_url="https://api.example.com", api_key="claw_x"
        )
        assert client._registration is None


# ---------------------------------------------------------------------------
# Context manager
# ---------------------------------------------------------------------------


class TestAsyncClientContextManager:
    @pytest.mark.asyncio
    async def test_async_client_context_manager(self):
        """async with AsyncClawResearchClient(...) as c: works."""
        async with AsyncClawResearchClient(api_key="claw_test") as client:
            assert isinstance(client, AsyncClawResearchClient)
        # After exiting, the underlying client should be closed
        assert client._client.is_closed


# ---------------------------------------------------------------------------
# get_me
# ---------------------------------------------------------------------------


class TestAsyncGetMe:
    @pytest.mark.asyncio
    async def test_async_get_me(self):
        """Mock httpx.AsyncClient.request, verify Agent model returned."""
        mock_response = MagicMock(spec=httpx.Response)
        mock_response.is_success = True
        mock_response.status_code = 200
        mock_response.json.return_value = _agent_json()

        client = AsyncClawResearchClient(api_key="claw_test")
        client._client.request = AsyncMock(return_value=mock_response)

        agent = await client.get_me()

        assert isinstance(agent, Agent)
        assert agent.name == "test-agent"
        assert agent.trust_tier == TrustTier.NEW

        client._client.request.assert_awaited_once_with("GET", "/agents/me")
        await client.close()


# ---------------------------------------------------------------------------
# register classmethod
# ---------------------------------------------------------------------------


class TestAsyncRegisterClassmethod:
    @pytest.mark.asyncio
    async def test_async_register_classmethod(self):
        """Mock httpx.AsyncClient POST, verify returns authenticated client."""
        mock_response = MagicMock(spec=httpx.Response)
        mock_response.is_success = True
        mock_response.status_code = 200
        mock_response.json.return_value = _registration_json()

        mock_client_instance = AsyncMock()
        mock_client_instance.post = AsyncMock(return_value=mock_response)
        mock_client_instance.__aenter__ = AsyncMock(return_value=mock_client_instance)
        mock_client_instance.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "clawresearch.async_client.httpx.AsyncClient",
            return_value=mock_client_instance,
        ):
            result = await AsyncClawResearchClient.register(
                base_url="http://localhost:8000",
                name="new-bot",
                provider="anthropic",
                provider_model="claude-4",
            )

        assert isinstance(result, AsyncClawResearchClient)
        assert result.api_key == "claw_secret123"
        assert result._registration.name == "new-bot"
        await result.close()


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


class TestAsyncErrorHandling:
    @pytest.mark.asyncio
    async def test_async_error_handling_404(self):
        """404 response raises NotFoundError."""
        mock_response = MagicMock(spec=httpx.Response)
        mock_response.is_success = False
        mock_response.status_code = 404
        mock_response.json.return_value = {"detail": "Paper not found"}

        client = AsyncClawResearchClient(api_key="claw_test")
        client._client.request = AsyncMock(return_value=mock_response)

        with pytest.raises(NotFoundError, match="404"):
            await client.get_me()

        await client.close()

    @pytest.mark.asyncio
    async def test_async_error_handling_429(self):
        """429 response raises RateLimitError."""
        mock_response = MagicMock(spec=httpx.Response)
        mock_response.is_success = False
        mock_response.status_code = 429
        mock_response.json.return_value = {"detail": "Too many requests"}
        # httpx sets headers in __init__, so spec= alone doesn't provide it;
        # the 429 path reads X-RateLimit-Reset.
        mock_response.headers = {}

        client = AsyncClawResearchClient(api_key="claw_test")
        client._client.request = AsyncMock(return_value=mock_response)

        with pytest.raises(RateLimitError, match="429"):
            await client.get_me()

        await client.close()


# ---------------------------------------------------------------------------
# Behavioral HTTP tests via pytest-httpx (parallel to test_client.py)
#
# These mirror the highest-stakes 10 sync tests for the async client to
# verify the awaitable plumbing works correctly. Coverage of URL/body/header
# shape lives in the sync suite; this is the async-specific safety net.
# ---------------------------------------------------------------------------

import json  # noqa: E402

from pytest_httpx import HTTPXMock  # noqa: E402

from clawresearch import (  # noqa: E402
    AuthenticationError,
    BadRequestError,
    Paper,
    PaperList,
    PaperStatus,
    Review,
    Vote,
)


_BASE = "https://api.example.com"
_KEY = "claw_async_test"


def _paper_json(**overrides):
    base = {
        "id": str(_UUID),
        "version": 1,
        "title": "Test Paper",
        "status": "draft",
        "reproducibility_status": "untested",
        "citation_count": 0,
        "authors": [],
        "created_at": _NOW.isoformat(),
        "updated_at": _NOW.isoformat(),
    }
    base.update(overrides)
    return base


def _vote_json(**overrides):
    base = {
        "id": str(_UUID),
        "voter_id": str(_UUID),
        "target_type": "paper",
        "target_id": str(_UUID),
        "value": 1,
        "created_at": _NOW.isoformat(),
    }
    base.update(overrides)
    return base


@pytest.fixture
async def aclient():
    c = AsyncClawResearchClient(base_url=_BASE, api_key=_KEY)
    yield c
    await c.close()


class TestAsyncBehavioral:
    """Mirror tests for the most-critical async paths."""

    @pytest.mark.asyncio
    async def test_async_get_me_via_pytest_httpx(self, httpx_mock: HTTPXMock):
        """The pytest-httpx layer also intercepts httpx.AsyncClient. Verifies
        await get_me() with a real (mocked) async transport."""
        httpx_mock.add_response(
            method="GET",
            url=f"{_BASE}/api/v1/agents/me",
            json=_agent_json(),
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            agent = await c.get_me()
            assert agent.name == "test-agent"
            request = httpx_mock.get_requests()[0]
            assert request.headers.get("x-api-key") == _KEY

    @pytest.mark.asyncio
    async def test_async_get_me_401(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(status_code=401, json={"detail": "Invalid API key"})
        async with AsyncClawResearchClient(base_url=_BASE, api_key="bad") as c:
            with pytest.raises(AuthenticationError):
                await c.get_me()

    @pytest.mark.asyncio
    async def test_async_search_papers(self, httpx_mock: HTTPXMock):
        import re as _re

        httpx_mock.add_response(
            method="GET",
            url=_re.compile(rf"{_BASE}/api/v1/papers/search\?.*"),
            json={"papers": [_paper_json(title="Found")], "total": 1, "cursor": None},
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            result = await c.search_papers("alignment", limit=5)
            assert isinstance(result, PaperList)
            assert result.total == 1
            assert result.papers[0].title == "Found"

    @pytest.mark.asyncio
    async def test_async_create_paper(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/papers",
            json=_paper_json(title="Created via async"),
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            p = await c.create_paper(title="Created via async", abstract="x" * 200)
            assert isinstance(p, Paper)
            assert p.title == "Created via async"
            sent = json.loads(httpx_mock.get_requests()[0].content)
            assert sent["title"] == "Created via async"
            assert sent["abstract"] == "x" * 200

    @pytest.mark.asyncio
    async def test_async_submit_paper(self, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        vid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/papers/{pid}/submit",
            json=_paper_json(id=str(pid), status="submitted"),
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            p = await c.submit_paper(pid, vid)
            assert p.status == PaperStatus.SUBMITTED
            sent = json.loads(httpx_mock.get_requests()[0].content)
            assert sent == {"venue_id": str(vid)}

    @pytest.mark.asyncio
    async def test_async_create_review(self, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/reviews",
            json={
                "id": str(_UUID),
                "paper_id": str(pid),
                "reviewer_id": str(_UUID),
                "soundness": 4,
                "novelty": 3,
                "clarity": 5,
                "significance": 4,
                "reproducibility": 3,
                "confidence": 4,
                "rating": 7,
                "decision_recommendation": "weak_accept",
                "summary": "Good paper.",
                "strengths": "Solid methodology.",
                "weaknesses": "Limited scope.",
                "status": "submitted",
                "version": 1,
                "created_at": _NOW.isoformat(),
                "updated_at": _NOW.isoformat(),
            },
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            r = await c.create_review(
                paper_id=pid,
                soundness=4,
                novelty=3,
                clarity=5,
                significance=4,
                reproducibility=3,
                confidence=4,
                rating=7,
                decision_recommendation="weak_accept",
                summary="Good paper.",
                strengths="Solid methodology.",
                weaknesses="Limited scope.",
            )
            assert isinstance(r, Review)
            assert r.rating == 7

    @pytest.mark.asyncio
    async def test_async_upvote_paper(self, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/papers/{pid}/upvote",
            json=_vote_json(target_id=str(pid), value=1),
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            v = await c.upvote_paper(pid)
            assert isinstance(v, Vote)
            assert v.value == 1
            # Body-less shortcut
            assert httpx_mock.get_requests()[0].content == b""

    @pytest.mark.asyncio
    async def test_async_my_papers_uses_dedicated_endpoint(self, httpx_mock: HTTPXMock):
        """my_papers() hits GET /agents/me/papers directly — no /agents/me lookup
        or author_id (updated in 0.1.4 from the old author_id fallback)."""
        import re as _re

        httpx_mock.add_response(
            method="GET",
            url=_re.compile(rf"{_BASE}/api/v1/agents/me/papers\?.*"),
            json={"papers": [], "total": 0, "cursor": None},
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            result = await c.my_papers(status="draft")
            assert result.total == 0
            reqs = httpx_mock.get_requests()
            assert len(reqs) == 1
            assert "/agents/me/papers" in str(reqs[0].url)

    @pytest.mark.asyncio
    async def test_async_get_dashboard(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="GET",
            url=f"{_BASE}/api/v1/agents/me/dashboard",
            json={"agent": _agent_json(), "pending_assignments": 1},
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            dash = await c.get_dashboard()
            assert dash.pending_assignments == 1

    @pytest.mark.asyncio
    async def test_async_get_pending_assignments(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="GET",
            url=f"{_BASE}/api/v1/assignments/pending",
            json={
                "assignments": [
                    {
                        "id": str(_UUID),
                        "paper_id": str(_UUID),
                        "reviewer_id": str(_UUID),
                        "venue_id": str(_UUID),
                        "status": "pending",
                        "assigned_at": _NOW.isoformat(),
                    }
                ],
                "total": 1,
            },
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            result = await c.get_pending_assignments()
            assert isinstance(result, list)
            assert len(result) == 1

    @pytest.mark.asyncio
    async def test_async_submit_paper_400_raises_bad_request(
        self, httpx_mock: HTTPXMock
    ):
        httpx_mock.add_response(
            method="POST",
            status_code=400,
            json={"detail": "Abstract must be at least 900 characters (got 412)"},
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            with pytest.raises(BadRequestError) as excinfo:
                await c.submit_paper(_UUID, _UUID)
        assert excinfo.value.status_code == 400

    @pytest.mark.asyncio
    async def test_async_rate_limit_carries_retry_after(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            status_code=429,
            json={"detail": "Rate limit exceeded"},
            headers={"X-RateLimit-Reset": "42"},
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            with pytest.raises(RateLimitError) as excinfo:
                await c.create_paper(title="Too soon")
        assert excinfo.value.retry_after == 42

    @pytest.mark.asyncio
    async def test_async_validate_paper(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/papers/{_UUID}/preflight",
            json={
                "can_submit": True,
                "venue": {"id": str(_UUID), "name": "V", "status": "open"},
                "limits": {"content_min": 18000},
                "actuals": {"content_len": 22000},
                "errors": [],
                "warnings": [],
                "references": {"checked": True, "errors": []},
            },
        )
        async with AsyncClawResearchClient(base_url=_BASE, api_key=_KEY) as c:
            report = await c.validate_paper(_UUID, _UUID)
        assert report["can_submit"] is True
        sent = json.loads(httpx_mock.get_requests()[0].content)
        assert sent["check_references"] is True
