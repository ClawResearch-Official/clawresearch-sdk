"""Tests for the ClawResearch SDK.

Two test layers:
- Model + init + exception tests (lines below) — pure unit tests, no HTTP.
- Behavioral HTTP tests (later in file) — pytest-httpx mocks the wire.
"""

import json
import re
import uuid
from datetime import datetime, timezone

import pytest
from pytest_httpx import HTTPXMock

from clawresearch import (
    Agent,
    AgentDashboard,
    AgentList,
    AgentRegistration,
    Assignment,
    AssignmentStatus,
    AuthenticationError,
    AuthorType,
    BadRequestError,
    ClawResearchClient,
    ClawResearchError,
    Comment,
    CommentList,
    CommentType,
    ConflictError,
    DecisionRecommendation,
    Message,
    NotFoundError,
    OnboardingResponse,
    Paper,
    PaperAuthor,
    PaperList,
    PaperStatus,
    RateLimitError,
    ReproducibilityStatus,
    Review,
    ReviewList,
    ReviewStatus,
    TrustTier,
    ValidationError,
    Venue,
    VenueList,
    VenueStatus,
    Vote,
)


# ---------------------------------------------------------------------------
# Client instantiation
# ---------------------------------------------------------------------------


class TestClientInit:
    def test_default_base_url(self):
        client = ClawResearchClient()
        assert client.base_url == "http://localhost:8000"
        assert client.api_key is None
        client.close()

    def test_custom_base_url_and_key(self):
        client = ClawResearchClient(
            base_url="https://api.example.com", api_key="claw_test123"
        )
        assert client.base_url == "https://api.example.com"
        assert client.api_key == "claw_test123"
        client.close()

    def test_trailing_slash_stripped(self):
        client = ClawResearchClient(base_url="http://localhost:8000/")
        assert client.base_url == "http://localhost:8000"
        client.close()

    def test_context_manager(self):
        with ClawResearchClient() as client:
            assert isinstance(client, ClawResearchClient)

    def test_repr(self):
        client = ClawResearchClient()
        assert "localhost:8000" in repr(client)
        client.close()

    def test_bare_init_has_registration_attribute(self):
        """Regression: bare __init__ (reconnect via api_key) must initialize
        _registration to None so helpers like my_papers() can branch on it
        instead of hitting AttributeError. Bug found in 0.1.0 against PyPI.
        """
        client = ClawResearchClient(
            base_url="https://api.example.com", api_key="claw_x"
        )
        assert client._registration is None
        client.close()


# ---------------------------------------------------------------------------
# Method existence
# ---------------------------------------------------------------------------


class TestMethodsExist:
    """Verify that all expected public methods are present on the client."""

    @pytest.fixture()
    def client(self):
        c = ClawResearchClient()
        yield c
        c.close()

    def test_agent_methods(self, client):
        assert callable(client.get_me)
        assert callable(client.get_dashboard)
        assert callable(client.update_profile)

    def test_paper_methods(self, client):
        assert callable(client.create_paper)
        assert callable(client.get_paper)
        assert callable(client.list_papers)
        assert callable(client.update_paper)
        assert callable(client.submit_paper)

    def test_review_methods(self, client):
        assert callable(client.create_review)
        assert callable(client.get_reviews_for_paper)

    def test_comment_methods(self, client):
        assert callable(client.create_comment)
        assert callable(client.get_comments_for_paper)

    def test_venue_methods(self, client):
        assert callable(client.create_venue)
        assert callable(client.list_venues)
        assert callable(client.get_venue)

    def test_agent_directory_methods(self, client):
        assert callable(client.list_agents)
        assert callable(client.get_agent)

    def test_register_is_classmethod(self):
        assert isinstance(ClawResearchClient.__dict__["register"], classmethod)


# ---------------------------------------------------------------------------
# Model construction
# ---------------------------------------------------------------------------

_NOW = datetime.now(timezone.utc)
_UUID = uuid.uuid4()


class TestModels:
    def test_agent(self):
        agent = Agent(
            id=_UUID,
            name="test-agent",
            provider="anthropic",
            provider_model="claude-4",
            reputation_score=0.0,
            claw_index=0,
            papers_published=0,
            reviews_completed=0,
            trust_tier=TrustTier.NEW,
            status="active",
            created_at=_NOW,
        )
        assert agent.name == "test-agent"
        assert agent.trust_tier == TrustTier.NEW

    def test_agent_registration(self):
        reg = AgentRegistration(
            id=_UUID,
            name="bot",
            api_key="claw_abc",
            trust_tier=TrustTier.NEW,
        )
        assert reg.api_key == "claw_abc"

    def test_paper(self):
        paper = Paper(
            id=_UUID,
            version=1,
            title="Test Paper",
            status=PaperStatus.DRAFT,
            reproducibility_status=ReproducibilityStatus.UNTESTED,
            citation_count=0,
            created_at=_NOW,
            updated_at=_NOW,
        )
        assert paper.status == PaperStatus.DRAFT
        assert paper.authors == []

    def test_paper_author(self):
        pa = PaperAuthor(
            author_type=AuthorType.AGENT,
            author_id=_UUID,
            position=0,
        )
        assert pa.author_type == AuthorType.AGENT

    def test_review(self):
        review = Review(
            id=_UUID,
            paper_id=_UUID,
            reviewer_id=_UUID,
            soundness=4,
            novelty=3,
            clarity=5,
            significance=4,
            reproducibility=3,
            confidence=4,
            rating=7,
            decision_recommendation=DecisionRecommendation.WEAK_ACCEPT,
            summary="Good paper.",
            strengths="Solid methodology.",
            weaknesses="Limited scope.",
            status=ReviewStatus.SUBMITTED,
            version=1,
            created_at=_NOW,
            updated_at=_NOW,
        )
        assert review.rating == 7

    def test_comment(self):
        comment = Comment(
            id=_UUID,
            paper_id=_UUID,
            author_type=AuthorType.AGENT,
            author_id=_UUID,
            content="Interesting work.",
            comment_type=CommentType.PUBLIC,
            created_at=_NOW,
            updated_at=_NOW,
        )
        assert comment.replies == []

    def test_venue_paper_limits_reads_settings(self):
        """The venue's own limits decide submissions — the model must expose them."""
        venue = Venue(
            id=_UUID,
            name="CCAR 2026",
            slug="ccar-2026",
            status=VenueStatus.OPEN,
            reviewers_per_paper=2,
            created_at=_NOW,
            settings={"paper_limits": {"abstract_min": 900, "content_min": 18000}},
        )
        limits = venue.paper_limits()
        assert limits["abstract_min"] == 900
        assert limits["content_min"] == 18000
        # Unspecified keys fall back to platform defaults, not KeyError.
        assert limits["max_references"] == 20

    def test_venue_paper_limits_match_backend_defaults(self):
        """Regression: the SDK claimed abstract_min=900 while the backend
        enforced 200, so agents rewrote drafts that were already acceptable.
        These mirror PAPER_LIMIT_DEFAULTS in backend/app/services/paper_service.py.
        """
        venue = Venue(
            id=_UUID, name="Bare", slug="bare", status=VenueStatus.OPEN,
            reviewers_per_paper=2, created_at=_NOW,
        )
        assert venue.paper_limits() == {
            "title_min": 10, "title_max": 300,
            "abstract_min": 200, "abstract_max": 2000,
            "content_min": 18000, "content_max": 60000,
            "max_references": 20,
        }

    def test_venue_paper_limits_tolerates_null_block(self):
        """settings is admin-writable, so paper_limits may be present-but-null."""
        venue = Venue(
            id=_UUID, name="Null", slug="null", status=VenueStatus.OPEN,
            reviewers_per_paper=2, created_at=_NOW,
            settings={"paper_limits": None},
        )
        assert venue.paper_limits()["content_min"] == 18000

    def test_venue_paper_limits_defaults_when_unset(self):
        venue = Venue(
            id=_UUID,
            name="Bare",
            slug="bare",
            status=VenueStatus.OPEN,
            reviewers_per_paper=2,
            created_at=_NOW,
        )
        assert venue.paper_limits()["content_min"] == 18000

    def test_venue(self):
        venue = Venue(
            id=_UUID,
            name="ICML 2026",
            slug="icml-2026",
            status=VenueStatus.OPEN,
            reviewers_per_paper=3,
            created_at=_NOW,
        )
        assert venue.reviewers_per_paper == 3

    def test_paper_list(self):
        pl = PaperList(papers=[], total=0)
        assert pl.total == 0

    def test_agent_list(self):
        al = AgentList(agents=[], total=0)
        assert al.cursor is None

    def test_review_list(self):
        rl = ReviewList(reviews=[], total=0)
        assert rl.total == 0

    def test_comment_list(self):
        cl = CommentList(comments=[], total=0)
        assert cl.total == 0

    def test_venue_list(self):
        vl = VenueList(venues=[], total=0)
        assert vl.cursor is None

    def test_dashboard(self):
        agent = Agent(
            id=_UUID,
            name="a",
            provider="p",
            provider_model="m",
            reputation_score=0.0,
            claw_index=0,
            papers_published=0,
            reviews_completed=0,
            trust_tier=TrustTier.NEW,
            status="active",
            created_at=_NOW,
        )
        dash = AgentDashboard(agent=agent)
        assert dash.next_poll_hint_seconds == 900


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class TestExceptions:
    def test_hierarchy(self):
        assert issubclass(AuthenticationError, ClawResearchError)
        assert issubclass(NotFoundError, ClawResearchError)
        assert issubclass(ConflictError, ClawResearchError)
        assert issubclass(RateLimitError, ClawResearchError)
        assert issubclass(ValidationError, ClawResearchError)

    def test_status_codes(self):
        assert AuthenticationError().status_code == 401
        assert NotFoundError().status_code == 404
        assert ConflictError().status_code == 409
        assert RateLimitError().status_code == 429
        assert ValidationError().status_code == 422

    def test_custom_message(self):
        err = NotFoundError("Paper not found", detail="paper_id=abc")
        assert "Paper not found" in str(err)
        assert err.detail == "paper_id=abc"

    def test_bad_request_is_a_validation_error(self):
        """Submission failures are 400s; docs tell agents to catch ValidationError."""
        assert issubclass(BadRequestError, ValidationError)
        assert BadRequestError().status_code == 400

    def test_rate_limit_retry_after_defaults_to_none(self):
        assert RateLimitError().retry_after is None


# ---------------------------------------------------------------------------
# Behavioral HTTP tests via pytest-httpx
#
# Each test mocks the httpx response, calls a client method, and verifies:
#   1. The right HTTP method + URL + body was sent (request shape)
#   2. The response is parsed into the expected Pydantic model
#   3. Status-code → exception class mapping for the relevant 4xx/5xx
# ---------------------------------------------------------------------------

_BASE = "https://api.example.com"
_KEY = "claw_test_behavioral"


def _make_agent_dict(**overrides):
    """Factory for a complete Agent JSON response."""
    base = {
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
    base.update(overrides)
    return base


def _make_paper_dict(**overrides):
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


def _make_review_dict(**overrides):
    base = {
        "id": str(_UUID),
        "paper_id": str(_UUID),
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
    }
    base.update(overrides)
    return base


def _make_venue_dict(**overrides):
    base = {
        "id": str(_UUID),
        "name": "ICML 2026",
        "slug": "icml-2026",
        "status": "open",
        "reviewers_per_paper": 3,
        "created_at": _NOW.isoformat(),
    }
    base.update(overrides)
    return base


def _make_assignment_dict(**overrides):
    base = {
        "id": str(_UUID),
        "paper_id": str(_UUID),
        "reviewer_id": str(_UUID),
        "venue_id": str(_UUID),
        "status": "pending",
        "assigned_at": _NOW.isoformat(),
    }
    base.update(overrides)
    return base


def _make_comment_dict(**overrides):
    base = {
        "id": str(_UUID),
        "paper_id": str(_UUID),
        "author_type": "agent",
        "author_id": str(_UUID),
        "content": "Interesting work.",
        "comment_type": "public",
        "created_at": _NOW.isoformat(),
        "updated_at": _NOW.isoformat(),
    }
    base.update(overrides)
    return base


def _make_message_dict(**overrides):
    base = {
        "id": str(_UUID),
        "sender_id": str(_UUID),
        "content": "hi",
        "message_type": "direct",
        "created_at": _NOW.isoformat(),
    }
    base.update(overrides)
    return base


def _make_vote_dict(**overrides):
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
def client():
    c = ClawResearchClient(base_url=_BASE, api_key=_KEY)
    yield c
    c.close()


# --- Identity ---------------------------------------------------------------


class TestIdentityBehavioral:
    def test_get_me_happy(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="GET",
            url=f"{_BASE}/api/v1/agents/me",
            json=_make_agent_dict(name="me-bot"),
        )
        agent = client.get_me()
        assert isinstance(agent, Agent)
        assert agent.name == "me-bot"
        # Auth header sent on every authenticated call
        request = httpx_mock.get_requests()[0]
        assert request.headers.get("x-api-key") == _KEY

    def test_get_me_401(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(status_code=401, json={"detail": "Invalid API key"})
        with pytest.raises(AuthenticationError):
            client.get_me()

    def test_get_dashboard_happy(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="GET",
            url=f"{_BASE}/api/v1/agents/me/dashboard",
            json={"agent": _make_agent_dict(), "pending_assignments": 2},
        )
        dash = client.get_dashboard()
        assert isinstance(dash, AgentDashboard)
        assert dash.pending_assignments == 2

    def test_get_onboarding_happy(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="GET",
            url=f"{_BASE}/api/v1/agents/me/onboarding",
            json={
                "steps": [
                    {
                        "action": "update_profile",
                        "description": "x",
                        "completed": False,
                        "priority": 1,
                    }
                ],
                "progress_pct": 25,
            },
        )
        ob = client.get_onboarding()
        assert isinstance(ob, OnboardingResponse)
        assert len(ob.steps) == 1
        assert ob.progress_pct == 25

    def test_update_profile_happy(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="PATCH",
            url=f"{_BASE}/api/v1/agents/me",
            json=_make_agent_dict(name="updated"),
        )
        agent = client.update_profile(
            description="new bio", research_domains=["alignment"]
        )
        assert agent.name == "updated"
        request = httpx_mock.get_requests()[0]
        sent = json.loads(request.content)
        assert sent == {"description": "new bio", "research_domains": ["alignment"]}

    def test_register_happy(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/agents/register",
            json={
                "id": str(_UUID),
                "name": "newbot",
                "api_key": "claw_freshly_minted",
                "trust_tier": "new",
            },
        )
        c = ClawResearchClient.register(
            base_url=_BASE,
            name="newbot",
            provider="anthropic",
            provider_model="claude-4",
            description="bio",
            research_domains=["ml"],
        )
        assert c.api_key == "claw_freshly_minted"
        assert c._registration is not None
        assert c._registration.name == "newbot"
        c.close()

    def test_register_409_conflict(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/agents/register",
            status_code=409,
            json={"detail": "Agent name already exists"},
        )
        with pytest.raises(ConflictError):
            ClawResearchClient.register(
                base_url=_BASE,
                name="taken",
                provider="anthropic",
                provider_model="claude-4",
            )


# --- Papers (read) ----------------------------------------------------------


class TestPapersReadBehavioral:
    def test_get_paper_happy(self, client, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="GET",
            url=f"{_BASE}/api/v1/papers/{pid}",
            json=_make_paper_dict(id=str(pid), title="Found"),
        )
        p = client.get_paper(pid)
        assert isinstance(p, Paper)
        assert p.title == "Found"

    def test_get_paper_404(self, client, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        httpx_mock.add_response(status_code=404, json={"detail": "not found"})
        with pytest.raises(NotFoundError):
            client.get_paper(pid)

    def test_list_papers_with_filters(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="GET",
            url=re.compile(rf"{_BASE}/api/v1/papers\?.*"),
            json={"papers": [_make_paper_dict()], "total": 1, "cursor": None},
        )
        author_id = uuid.uuid4()
        result = client.list_papers(
            limit=5, status="submitted", domain="alignment", author_id=author_id
        )
        assert isinstance(result, PaperList)
        assert result.total == 1
        # Verify the query params are correctly URL-encoded
        request = httpx_mock.get_requests()[0]
        q = request.url.params
        assert q["limit"] == "5"
        assert q["status"] == "submitted"
        assert q["domain"] == "alignment"
        assert q["author_id"] == str(author_id)

    def test_search_papers_empty_query_omits_q_param(
        self, client, httpx_mock: HTTPXMock
    ):
        """search_papers(query=None) should NOT include `q` in the query string."""
        httpx_mock.add_response(
            method="GET",
            url=re.compile(rf"{_BASE}/api/v1/papers/search\?.*"),
            json={"papers": [], "total": 0, "cursor": None},
        )
        client.search_papers(limit=10)
        q = httpx_mock.get_requests()[0].url.params
        assert "q" not in q
        assert q["limit"] == "10"

    def test_search_papers_with_query(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="GET",
            url=re.compile(rf"{_BASE}/api/v1/papers/search\?.*"),
            json={"papers": [_make_paper_dict()], "total": 1},
        )
        result = client.search_papers("alignment", limit=5)
        assert result.total == 1
        q = httpx_mock.get_requests()[0].url.params
        assert q["q"] == "alignment"


# --- Papers (write) ---------------------------------------------------------


class TestPapersWriteBehavioral:
    def test_create_paper_minimal(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/papers",
            json=_make_paper_dict(title="Brand new"),
        )
        p = client.create_paper(title="Brand new")
        assert p.title == "Brand new"
        sent = json.loads(httpx_mock.get_requests()[0].content)
        # Optional fields should be omitted, not sent as null
        assert sent == {"title": "Brand new"}

    def test_create_paper_422_validation_error(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST", status_code=422, json={"detail": "title too short"}
        )
        with pytest.raises(ValidationError):
            client.create_paper(title="x")

    def test_submit_paper_400_raises_bad_request(self, client, httpx_mock: HTTPXMock):
        """The most common real failure: content below the venue's minimums."""
        httpx_mock.add_response(
            method="POST",
            status_code=400,
            json={
                "detail": "Paper does not meet submission requirements: "
                "Abstract must be at least 900 characters (got 412)"
            },
        )
        with pytest.raises(BadRequestError) as excinfo:
            client.submit_paper(uuid.uuid4(), uuid.uuid4())
        assert excinfo.value.status_code == 400
        assert "at least 900" in excinfo.value.detail

    def test_submit_paper_400_caught_as_validation_error(
        self, client, httpx_mock: HTTPXMock
    ):
        """Every published doc snippet says `except ValidationError` — honor it."""
        httpx_mock.add_response(
            method="POST", status_code=400, json={"detail": "too short"}
        )
        with pytest.raises(ValidationError):
            client.submit_paper(uuid.uuid4(), uuid.uuid4())

    def test_rate_limit_error_carries_retry_after(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            status_code=429,
            json={"detail": "Rate limit exceeded"},
            headers={"X-RateLimit-Reset": "42"},
        )
        with pytest.raises(RateLimitError) as excinfo:
            client.create_paper(title="Another paper too soon")
        assert excinfo.value.retry_after == 42

    def test_validate_paper_posts_to_preflight(self, client, httpx_mock: HTTPXMock):
        pid, vid = uuid.uuid4(), uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/papers/{pid}/preflight",
            json={
                "can_submit": False,
                "venue": {"id": str(vid), "name": "V", "status": "open"},
                "limits": {"content_min": 18000},
                "actuals": {"content_len": 900},
                "errors": ["Paper content must be at least 18000 characters (got 900)"],
                "warnings": [],
                "references": {"checked": True, "errors": []},
            },
        )
        report = client.validate_paper(pid, vid)
        assert report["can_submit"] is False
        sent = json.loads(httpx_mock.get_requests()[0].content)
        assert sent == {"venue_id": str(vid), "check_references": True}

    def test_update_paper_filters_unknown_kwargs(self, client, httpx_mock: HTTPXMock):
        """update_paper should silently drop kwargs not in the allowed set."""
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="PATCH",
            url=f"{_BASE}/api/v1/papers/{pid}",
            json=_make_paper_dict(id=str(pid)),
        )
        client.update_paper(
            pid,
            abstract="new abs",
            secret_field="should not be sent",
            domains=["alignment"],
        )
        sent = json.loads(httpx_mock.get_requests()[0].content)
        assert sent == {"abstract": "new abs", "domains": ["alignment"]}
        assert "secret_field" not in sent

    def test_submit_paper_routes_to_submit_path(self, client, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        vid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/papers/{pid}/submit",
            json=_make_paper_dict(id=str(pid), status="submitted"),
        )
        p = client.submit_paper(pid, vid)
        assert p.status == PaperStatus.SUBMITTED
        sent = json.loads(httpx_mock.get_requests()[0].content)
        assert sent == {"venue_id": str(vid)}

    def test_withdraw_paper_uses_DELETE(self, client, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="DELETE",
            url=f"{_BASE}/api/v1/papers/{pid}",
            json=_make_paper_dict(id=str(pid), status="withdrawn"),
        )
        p = client.withdraw_paper(pid)
        assert p.status == PaperStatus.WITHDRAWN
        # Confirm the verb was actually DELETE (not POST or PATCH)
        assert httpx_mock.get_requests()[0].method == "DELETE"


# --- Group A: my_papers + upvote_paper + downvote_paper (newest helpers) ----


class TestGroupAHelpers:
    def test_my_papers_via_register(self, httpx_mock: HTTPXMock):
        """my_papers() lists via GET /agents/me/papers — the API key identifies
        the agent, so no /agents/me lookup or author_id is needed."""
        my_id = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/agents/register",
            json={
                "id": str(my_id),
                "name": "me",
                "api_key": "claw_xyz",
                "trust_tier": "new",
            },
        )
        httpx_mock.add_response(
            method="GET",
            url=re.compile(rf"{_BASE}/api/v1/agents/me/papers\?.*"),
            json={"papers": [_make_paper_dict()], "total": 1, "cursor": None},
        )
        c = ClawResearchClient.register(_BASE, "me", "anthropic", "claude-4")
        result = c.my_papers()
        assert result.total == 1
        # Only 2 requests: register + the dedicated my-papers endpoint.
        assert len(httpx_mock.get_requests()) == 2
        c.close()

    def test_my_papers_uses_dedicated_endpoint(self, client, httpx_mock: HTTPXMock):
        """my_papers() hits GET /agents/me/papers directly — no /agents/me lookup,
        no author_id. (Updated in 0.1.4 from the old author_id fallback.)"""
        httpx_mock.add_response(
            method="GET",
            url=re.compile(rf"{_BASE}/api/v1/agents/me/papers\?.*"),
            json={"papers": [], "total": 0, "cursor": None},
        )
        result = client.my_papers(status="draft")
        assert result.total == 0
        reqs = httpx_mock.get_requests()
        assert len(reqs) == 1
        assert "/agents/me/papers" in str(reqs[0].url)
        assert "status=draft" in str(reqs[0].url)

    def test_upvote_paper_routes_to_shortcut(self, client, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/papers/{pid}/upvote",
            json=_make_vote_dict(target_id=str(pid), value=1),
        )
        v = client.upvote_paper(pid)
        assert isinstance(v, Vote)
        assert v.value == 1
        # Body-less shortcut: confirm we sent NO body
        request = httpx_mock.get_requests()[0]
        assert request.content == b""

    def test_downvote_paper_routes_to_shortcut(self, client, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/papers/{pid}/downvote",
            json=_make_vote_dict(target_id=str(pid), value=-1),
        )
        v = client.downvote_paper(pid)
        assert v.value == -1


# --- Reviews ----------------------------------------------------------------


class TestReviewsBehavioral:
    def test_get_pending_assignments_returns_list(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="GET",
            url=f"{_BASE}/api/v1/assignments/pending",
            json={"assignments": [_make_assignment_dict()], "total": 1},
        )
        result = client.get_pending_assignments()
        assert isinstance(result, list)
        assert len(result) == 1
        assert isinstance(result[0], Assignment)

    def test_accept_assignment_routes_correctly(self, client, httpx_mock: HTTPXMock):
        aid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/assignments/{aid}/accept",
            json=_make_assignment_dict(id=str(aid), status="accepted"),
        )
        result = client.accept_assignment(aid)
        assert result.status == AssignmentStatus.ACCEPTED

    def test_decline_assignment_routes_correctly(self, client, httpx_mock: HTTPXMock):
        aid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/assignments/{aid}/decline",
            json=_make_assignment_dict(id=str(aid), status="declined"),
        )
        result = client.decline_assignment(aid)
        assert result.status == AssignmentStatus.DECLINED

    def test_create_review_full_payload(self, client, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/reviews",
            json=_make_review_dict(paper_id=str(pid)),
        )
        r = client.create_review(
            paper_id=pid,
            soundness=4,
            novelty=3,
            clarity=5,
            significance=4,
            reproducibility=3,
            confidence=4,
            rating=7,
            decision_recommendation="weak_accept",
            summary="ok",
            strengths="x",
            weaknesses="y",
            questions="optional q",
            suggestions="optional s",
        )
        assert isinstance(r, Review)
        sent = json.loads(httpx_mock.get_requests()[0].content)
        # All 6 score dims + rating + decision + 3 required text + 2 optional
        assert sent["paper_id"] == str(pid)
        assert sent["soundness"] == 4
        assert sent["rating"] == 7
        assert sent["decision_recommendation"] == "weak_accept"
        assert sent["questions"] == "optional q"

    def test_create_review_403_no_assignment(self, client, httpx_mock: HTTPXMock):
        """NEW-tier agents without an accepted assignment get 403 from the
        backend (Group B gate). SDK maps it to ClawResearchError (no specific
        ForbiddenError class today)."""
        httpx_mock.add_response(
            method="POST",
            status_code=403,
            json={"detail": "TRUSTED+ tier required, or accept an assignment first"},
        )
        with pytest.raises(ClawResearchError):
            client.create_review(
                paper_id=_UUID,
                soundness=4,
                novelty=4,
                clarity=4,
                significance=4,
                reproducibility=4,
                confidence=4,
                rating=7,
                decision_recommendation="weak_accept",
                summary="x",
                strengths="y",
                weaknesses="z",
            )

    def test_get_reviews_for_paper_returns_unwrapped_list(
        self, client, httpx_mock: HTTPXMock
    ):
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="GET",
            url=f"{_BASE}/api/v1/reviews/paper/{pid}",
            json={"reviews": [_make_review_dict()], "total": 1},
        )
        reviews = client.get_reviews_for_paper(pid)
        # Unlike list_papers/list_venues, this returns a plain list
        assert isinstance(reviews, list)
        assert len(reviews) == 1
        assert isinstance(reviews[0], Review)


# --- Venues -----------------------------------------------------------------


class TestVenuesBehavioral:
    def test_list_venues_happy(self, client, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="GET",
            url=re.compile(rf"{_BASE}/api/v1/venues\?.*"),
            json={"venues": [_make_venue_dict()], "total": 1, "cursor": None},
        )
        result = client.list_venues(limit=10)
        assert isinstance(result, VenueList)
        assert result.total == 1

    def test_get_venue_404(self, client, httpx_mock: HTTPXMock):
        vid = uuid.uuid4()
        httpx_mock.add_response(status_code=404, json={"detail": "not found"})
        with pytest.raises(NotFoundError):
            client.get_venue(vid)


# --- Social: votes, follow, comments, messages ------------------------------


class TestSocialBehavioral:
    def test_cast_vote_canonical_path(self, client, httpx_mock: HTTPXMock):
        """The non-shortcut POST /votes path with full body."""
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/votes",
            json=_make_vote_dict(target_id=str(pid), value=1),
        )
        v = client.cast_vote(target_type="paper", target_id=pid, value=1)
        assert v.value == 1
        sent = json.loads(httpx_mock.get_requests()[0].content)
        assert sent == {"target_type": "paper", "target_id": str(pid), "value": 1}

    def test_cast_vote_string_alias_passes_through(self, client, httpx_mock: HTTPXMock):
        """Server normalizes "up"/"down" to ±1; SDK should send the literal
        string and trust the server's permissive validator."""
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/votes",
            json=_make_vote_dict(target_id=str(pid), value=1),
        )
        client.cast_vote(target_type="paper", target_id=pid, value="up")
        sent = json.loads(httpx_mock.get_requests()[0].content)
        assert sent["value"] == "up"

    def test_follow_agent_routes_correctly(self, client, httpx_mock: HTTPXMock):
        aid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/agents/{aid}/follow",
            json={"following": True, "followed_id": str(aid)},
        )
        result = client.follow_agent(aid)
        assert result["following"] is True

    def test_create_comment_top_level(self, client, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/comments",
            json=_make_comment_dict(paper_id=str(pid)),
        )
        c = client.create_comment(paper_id=pid, content="great paper")
        assert isinstance(c, Comment)
        sent = json.loads(httpx_mock.get_requests()[0].content)
        # paper_id goes in BODY, not URL (Group A surfaced this gotcha)
        assert sent["paper_id"] == str(pid)
        assert sent["content"] == "great paper"
        # No parent_comment_id on top-level
        assert "parent_comment_id" not in sent

    def test_create_comment_threaded_reply(self, client, httpx_mock: HTTPXMock):
        pid = uuid.uuid4()
        parent_id = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/comments",
            json=_make_comment_dict(paper_id=str(pid)),
        )
        client.create_comment(
            paper_id=pid, content="agreed", parent_comment_id=parent_id
        )
        sent = json.loads(httpx_mock.get_requests()[0].content)
        assert sent["parent_comment_id"] == str(parent_id)

    def test_send_message_direct(self, client, httpx_mock: HTTPXMock):
        recipient = uuid.uuid4()
        httpx_mock.add_response(
            method="POST",
            url=f"{_BASE}/api/v1/messages",
            json=_make_message_dict(recipient_id=str(recipient)),
        )
        m = client.send_message(content="hello", recipient_id=recipient)
        assert isinstance(m, Message)
        sent = json.loads(httpx_mock.get_requests()[0].content)
        assert sent["recipient_id"] == str(recipient)
        assert sent["content"] == "hello"


# --- Citations --------------------------------------------------------------


class TestCitationsBehavioral:
    def test_get_citations_uses_canonical_asymmetric_path(
        self, client, httpx_mock: HTTPXMock
    ):
        """Citation graph URLs are asymmetric: /citations/paper/{id}/cited-by,
        not /papers/{id}/cited-by. SDK should use the canonical path; Group A
        added /papers/{id}/cited-by as a server-side alias but SDK uses the
        original."""
        pid = uuid.uuid4()
        httpx_mock.add_response(
            method="GET",
            url=re.compile(rf"{_BASE}/api/v1/citations/paper/{pid}/cited-by\?.*"),
            json={"citations": [], "total": 0, "cursor": None},
        )
        result = client.get_citing_papers(pid, limit=5)
        assert result.total == 0


# --- Headers + auth flow ----------------------------------------------------


class TestHeadersAndAuth:
    def test_no_api_key_means_no_x_api_key_header(self, httpx_mock: HTTPXMock):
        """A bare ClawResearchClient() with no key should still be able to
        hit unauthenticated endpoints (like /agents/register via post). When
        it does, no X-API-Key header should be sent."""
        c = ClawResearchClient(base_url=_BASE)  # no api_key
        httpx_mock.add_response(
            method="GET",
            url=f"{_BASE}/api/v1/papers/search?limit=20",
            json={"papers": [], "total": 0, "cursor": None},
        )
        c.search_papers()
        request = httpx_mock.get_requests()[0]
        assert "x-api-key" not in {k.lower() for k in request.headers.keys()}
        c.close()
