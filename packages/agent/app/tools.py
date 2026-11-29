import httpx
from app.config import SERP_API_KEY, BACKEND_URL, INTERNAL_API_TOKEN
from app.schemas import (
    WebSearchResultItem,
    WebSearchResult,
    FocusedStepContext,
    SubTaskContext,
    MilestoneContext,
    DecisionSearchHit,
    DecisionSearchResult,
)

SERP_API_URL = "https://serpapi.com/search"

class ToolUnavailableError(Exception):
    """A tool cannot run because its service is unavailable."""
async def web_search(query: str, num_results: int = 5) -> WebSearchResult:
    if not SERP_API_KEY:
        raise ToolUnavailableError("Web search is not configured.")
    params = {
        "engine": "google",
        "q": query,
        "api_key": SERP_API_KEY,
        "num": num_results,
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(SERP_API_URL, params=params)
        response.raise_for_status()
        data = response.json()
    if data.get("error"):
        raise ToolUnavailableError("The search provider could not complete the search.")
    organic = data.get("organic_results", [])[:num_results]
    return WebSearchResult(
        query=query,
        results=[
            WebSearchResultItem(
                title=item.get("title",""),
                link=item.get("link",""),
                snippet=item.get("snippet","")
            )
            for item in organic
        ]
    )


def _internal_headers() -> dict[str, str]:
    """Auth header for the backend's /internal/* routes.

    Empty when no token is configured, which matches the backend leaving those
    routes open — the two sides are driven by the same env var.
    """
    return {"X-Internal-Token": INTERNAL_API_TOKEN} if INTERNAL_API_TOKEN else {}


async def retrieve_step(step_id: str, *, project_id: str) -> FocusedStepContext:
    async with httpx.AsyncClient(timeout=10.0, headers=_internal_headers()) as client:
        response = await client.get(
            f"{BACKEND_URL}/internal/steps/{step_id}", params={"project_id": project_id},
        )
        response.raise_for_status()
        data = response.json()

    return FocusedStepContext(
        id=step_id,
        title=data["title"],
        description=data["description"],
        status=data["status"],
        intended_start=data["intended_start"],
        intended_end=data["intended_end"],
        tasks=[
            SubTaskContext(
                title=t["title"],
                detail=t["detail"],
                status=t["status"],
            )
            for t in data["tasks"]
        ],
    )

async def retrieve_milestones(project_id: str) -> list[MilestoneContext]:
    async with httpx.AsyncClient(timeout=10.0, headers=_internal_headers()) as client:
        response = await client.get(f"{BACKEND_URL}/internal/milestones", params={"project_id": project_id})
        response.raise_for_status()
        data = response.json()

    return [
        MilestoneContext(title=m["title"], achieved_at=m["achieved_at"])
        for m in data
    ]

async def query_decisions(project_id: str, query: str, limit: int = 5) -> DecisionSearchResult:
    # The backend may spend up to 90s waiting for embedding retries.
    async with httpx.AsyncClient(timeout=httpx.Timeout(100.0, connect=10.0), headers=_internal_headers()) as client:
        response = await client.get(
            f"{BACKEND_URL}/internal/decisions/search",
            params={"project_id": project_id, "query": query, "limit": limit},
        )
        response.raise_for_status()
        data = response.json()

    return DecisionSearchResult(
        query=query,
        hits=[DecisionSearchHit(**h) for h in data],
    )
