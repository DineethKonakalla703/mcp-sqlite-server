"""Conversational AI Agent endpoint for natural language tool execution."""

from typing import Dict, List, Literal, Optional
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from bridge.agent.orchestrator import orchestrator
from bridge.config import MAX_MESSAGE_LENGTH

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=MAX_MESSAGE_LENGTH)
    mode: Optional[Literal["offline", "live_ai"]] = None
    session_id: Optional[str] = Field(default=None, max_length=128)
    conversation_history: Optional[List[Dict[str, str]]] = Field(default=None, max_length=50)


@router.post("")
async def process_chat_message(
    payload: ChatRequest,
    x_session_id: Optional[str] = Header(default=None, alias="X-Session-Id"),
):
    """Process natural language request, invoke appropriate MCP tool(s), and return trace."""
    if not payload.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    session_id = (payload.session_id or x_session_id or "").strip() or None
    try:
        return await orchestrator.process_chat(
            user_message=payload.message.strip(),
            requested_mode=payload.mode,
            conversation_history=payload.conversation_history,
            session_id=session_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Chat processing error: {exc}")
