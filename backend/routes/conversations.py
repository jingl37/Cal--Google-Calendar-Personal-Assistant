"""Saved chats with Lately."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from supabase_store import (
    AuthUser,
    create_conversation as db_create_conversation,
    current_user,
    get_conversation as db_get_conversation,
    list_conversations as db_list_conversations,
)

router = APIRouter()


class ConversationInput(BaseModel):
    name: str = "there"


def conversation_title(message: str) -> str:
    """Use the first few words of a new chat as its sidebar title."""
    words = message.strip().split()
    return " ".join(words[:7]).rstrip(".,!? ") or "New conversation"


async def get_or_create_conversation(user, conversation_id, first_message="New conversation"):
    """Reuse an owned conversation or create one in the signed-in user's account."""
    conversation = await db_get_conversation(user, conversation_id) if conversation_id else None
    if conversation:
        return conversation
    return await db_create_conversation(user, conversation_title(first_message))



@router.get("/api/conversations")
async def list_conversations(user: AuthUser = Depends(current_user)):
    # The sidebar only needs the most recently updated chats.
    return {"conversations": await db_list_conversations(user)}


@router.post("/api/conversations")
async def create_conversation(input_data: ConversationInput, user: AuthUser = Depends(current_user)):
    return await db_create_conversation(user)


@router.get("/api/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, user: AuthUser = Depends(current_user)):
    conversation = await db_get_conversation(user, conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation
