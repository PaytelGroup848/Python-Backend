from pydantic import BaseModel, Field


class ConversationMessage(BaseModel):
    role: str
    content: str


class ConversationContext(BaseModel):
    conversation_id: int
    workspace_id: int | None = None
    organization_id: int | None = None
    messages: list[ConversationMessage] = Field(default_factory=list)


class ConversationResponse(BaseModel):
    conversation_id: int
    prompt: str
    history: list[str]
