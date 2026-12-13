"""Conversational AI Agent endpoint bound to authenticated local sessions."""

from typing import Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from bridge.agent.orchestrator import orchestrator
from bridge.auth import AuthenticatedSession, require_csrf_session
from bridge.config import MAX_MESSAGE_LENGTH

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=MAX_MESSAGE_LENGTH)
    mode: Optional[Literal["offline", "live_ai"]] = None
    conversation_history: Optional[List[Dict[str, str]]] = Field(default=None, max_length=50)


@router.post("")
async def process_chat_message(
    payload: ChatRequest,
    session: AuthenticatedSession = Depends(require_csrf_session),
):
    """Process natural language request, bind writes to authenticated session, and return trace."""
    if not payload.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    try:
        return await orchestrator.process_chat(
            user_message=payload.message.strip(),
            requested_mode=payload.mode,
            conversation_history=payload.conversation_history,
            session_id=session.session_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Chat processing error: {exc}")
