import logging
import asyncio
import httpx
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from pydantic_ai import Agent, AgentRunResultEvent, RunContext
from time import perf_counter
from typing import Literal, TypeVar
from uuid import uuid4

from pydantic import BaseModel
from fastapi import HTTPException

from pydantic_ai.models.google import GoogleModel
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, ToolCallPart, UserPromptPart, TextPart
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    RetryPromptPart,
    PartStartEvent,
    PartDeltaEvent,
    TextPartDelta,
)
from pydantic_ai.usage import UsageLimits
from pydantic_ai.exceptions import ModelHTTPError, UsageLimitExceeded
from app import tools
from app.usage import track_usage
from app.config import GEMINI_API_KEY, GEMINI_MODEL
from app.reliability import get_chat_client, ai_error, CHAT_TIMEOUT_SECONDS
from app.schemas import ChatMessage, WebSearchResult
from dataclasses import dataclass
from app.schemas import DecisionSearchResult, FocusedStepContext, MilestoneContext
from app.history import serialize_turn
MODEL = f"google:{GEMINI_MODEL}"

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
T = TypeVar("T")
class ToolFailure(BaseModel):
    ok: Literal[False] = False
    code: str
    message: str

async def execute_tool(
    name: str,
    operation: Callable[[], Awaitable[T]],
) -> T | ToolFailure:
    call_id = uuid4().hex
    started = perf_counter()

    def emit(event_type: str, **details: object) -> None:
        event = {
            "type": event_type,
            "call_id": call_id,
            "name": name,
            **details,
        }
        logger.info("TOOL_EVENT %s", json.dumps(event))

    def failure(code: str, message: str) -> ToolFailure:
        emit(
            "tool_end",
            status="error",
            code=code,
            duration_ms=round((perf_counter() - started) * 1000),
        )
        return ToolFailure(code=code, message=message)

    emit("tool_start")

    try:
        result = await operation()
    except tools.ToolUnavailableError:
        return failure(
            "unavailable",
            "This tool is unavailable. Explain the limitation and do not "
            "invent its results or repeat the same call in this turn.",
        )
    except httpx.TimeoutException:
        return failure(
            "timeout",
            "The tool timed out. Continue with available information and "
            "explain what could not be verified. Do not repeat this call "
            "in this turn.",
        )
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status == 404:
            return failure(
                "not_found",
                "The requested resource was not found or is not accessible "
                "in this project. Do not guess another resource ID.",
            )
        return failure(
            "service_error",
            "The tool service could not complete the request. Explain the "
            "limitation and do not repeat the same call in this turn.",
        )
    except httpx.RequestError:
        return failure(
            "connection_error",
            "The tool service could not be reached. Continue with available "
            "information and do not repeat this call in this turn.",
        )
    except asyncio.CancelledError:
        emit("tool_end", status="cancelled")
        raise
    except Exception as exc:
        # Unexpected bugs must remain visible, without logging secret URLs.
        emit(
            "tool_end",
            status="error",
            code="unexpected_error",
            error_type=type(exc).__name__,
        )
        raise

    emit(
        "tool_end",
        status="success",
        duration_ms=round((perf_counter() - started) * 1000),
    )
    return result
@dataclass
class ChatDeps:
    project_id: str

def to_pydantic_history(history: list[ChatMessage]) -> list[ModelMessage]:
    messages: list[ModelMessage] = []
    for m in history:
        if m.role == "user":
            messages.append(ModelRequest(parts=[UserPromptPart(content=m.content)]))
        else:
            messages.append(ModelResponse(parts=[TextPart(content=m.content)]))  
    return messages

def build_agent(system_instruction: str) -> Agent:
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is required for chat")
    model = GoogleModel(GEMINI_MODEL, provider=GoogleProvider(client=get_chat_client()))
    agent = Agent(model, system_prompt=system_instruction)
    
    @agent.tool_plain
    async def web_search(query: str, num_results: int = 5) -> WebSearchResult | ToolFailure:
        """Search the web for information not present in the project context or conversation."""
        return await execute_tool(
            "web_search",
            lambda: tools.web_search(query, num_results)
        )

    @agent.tool
    async def retrieve_milestones(ctx: RunContext[ChatDeps]) -> list[MilestoneContext] | ToolFailure:
        """Get this project's milestones and whether each has been achieved."""
        return await execute_tool(
            "retrieve_milestones",
            lambda: tools.retrieve_milestones(ctx.deps.project_id),
        )

    @agent.tool
    async def query_decisions(ctx: RunContext[ChatDeps], query: str) -> DecisionSearchResult | ToolFailure:
        """Search past project decisions semantically related to query."""
        return await execute_tool(
            "query_decisions",
            lambda: tools.query_decisions(ctx.deps.project_id, query),
        )

    @agent.tool
    async def retrieve_step(ctx: RunContext[ChatDeps], step_id: str) -> FocusedStepContext | ToolFailure:
        """Get details and tasks for a specific project step by id."""
        return await execute_tool(
            "retrieve_step",
            lambda: tools.retrieve_step(
                step_id,
                project_id=ctx.deps.project_id,
            ),
        )
    return agent


async def stream_chat(
    agent: Agent,
    prompt: str,
    deps: ChatDeps,
    message_history: list[ModelMessage],
) -> AsyncIterator[dict[str, object]]:
    completed = False
    text_sent = False
    try:
        with track_usage("chat", GEMINI_MODEL) as usage:
            async with asyncio.timeout(CHAT_TIMEOUT_SECONDS):
                async with agent.run_stream_events(
                    prompt,
                    deps = deps,
                    message_history=message_history,
                    usage_limits=UsageLimits(tool_calls_limit=6)
                ) as events:
                    async for event in events:
                        if isinstance(event, PartStartEvent):
                            if isinstance(event.part, TextPart):
                                # Separate distinct text parts, including text before
                                # and after a tool call.
                                if text_sent:
                                    yield {"content": "\n\n"}
                                if event.part.content:
                                    text_sent = True
                                    yield {"content": event.part.content}

                        elif isinstance(event, PartDeltaEvent):
                            if isinstance(event.delta, TextPartDelta):
                                chunk = event.delta.content_delta
                                if chunk:
                                    text_sent = True
                                    yield {"content": chunk}

                        elif isinstance(event, FunctionToolCallEvent):
                            yield {
                                "type": "tool_start",
                                "call_id": event.tool_call_id,
                                "name": event.part.tool_name,
                            }
                        elif isinstance(event, FunctionToolResultEvent):
                            part = event.part
                            if isinstance(part, RetryPromptPart):
                                status = "error"
                                code = "retry_requested"
                            else:
                                content = part.content
                                if isinstance(content, ToolFailure):
                                    status = "error"
                                    code = content.code
                                elif (isinstance(content, dict) and content.get("ok") is False):
                                    status = "error"
                                    code = str(content.get("code", "tool_failed"))
                                else:
                                    status = "success"
                                    code = None
                            yield {
                                "type": "tool_end",
                                "call_id": event.tool_call_id,
                                "name": part.tool_name,
                                "status": status,
                                "code": code,
                            }
                        elif isinstance(event, AgentRunResultEvent):
                            result = event.result
                            try:
                                usage.chat(result.usage)
                            except Exception:
                                logger.warning(
                                    "Could not read chat usage metadata; "
                                    "returning the completed reply"
                                )
                            if not text_sent and result.output:
                                yield {"content": result.output}

                            yield{
                                "type": "native_turn",
                                "format_version": 1,
                                "messages_json": serialize_turn(result.new_messages()),
                            }
                            completed = True
            if not completed:
                raise HTTPException(
                    502,
                    "The AI response ended before completion. Please try again.",
                )
    except UsageLimitExceeded as exc:
        raise HTTPException(
            502,
            "Processing limit reached. Please narrow your question.",
        ) from exc
    except ModelHTTPError as exc:
        raise ai_error(exc) from exc
    except (TimeoutError, httpx.TransportError) as exc:
        raise ai_error(exc) from exc
    except HTTPException:
        raise
    except Exception:
        logger.exception(
            "Streaming chat failed for project %s",
            deps.project_id,
        )
        raise HTTPException(
            502,
            "Something went wrong while answering. Please try again.",
        )
