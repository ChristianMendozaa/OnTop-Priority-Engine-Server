from pydantic import BaseModel
from typing import List, Optional

class AnchorUploadResponse(BaseModel):
    message: str
    anchors_count: int

class AuditEntry(BaseModel):
    ticket_id: str
    verdict: str  # "CORRECT" or "WRONG"
    reason: str

class TicketProcessingResponse(BaseModel):
    ticket_id: str
    final_score: float
    last_message_full: str

class ProcessTicketsResponse(BaseModel):
    processed_count: int
    urgent_count: int
    ignored_count: int
    results: List[TicketProcessingResponse]
    audit_accuracy: Optional[float] = None
    audit_log: Optional[List[AuditEntry]] = None

class ConversationMessage(BaseModel):
    message_id: str
    sender_type: str  # 'customer' or 'agent'
    message_text: str
    sent_at: str

class TicketConversationResponse(BaseModel):
    ticket_id: str
    client_name: str
    status: str
    messages: List[ConversationMessage]

class AuditResponse(BaseModel):
    accuracy_score: float
    audit_log: List[AuditEntry]

class AuditRequest(BaseModel):
    tickets: List[TicketProcessingResponse]
    k: int = 30
