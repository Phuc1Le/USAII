"""At-most-once chat execution with durable replay of terminal SSE responses.

A crash leaves an uncertain receipt: never automatically execute it again.
This deliberately favors avoiding duplicate side effects over automatic recovery.
"""
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import IntegrityError
from app.database import session_scope
from app.models import ChatRequestReceipt


def claim(session_id: int, request_id: str, content: str):
    with session_scope() as db:
        db.add(ChatRequestReceipt(session_id=session_id, request_id=request_id, content=content))
        try:
            db.commit()
            return None
        except IntegrityError:
            db.rollback()
            receipt = db.get(ChatRequestReceipt, (session_id, request_id))
            if receipt is None:
                raise
            if receipt.content != content:
                raise HTTPException(409, 'Request ID already used for different content.')
            if receipt.response is None:
                raise HTTPException(409, 'This request is still running or its outcome is uncertain. Reload the chat before trying again.')
            return StreamingResponse(iter([receipt.response]), media_type='text/event-stream')


def remember(response: StreamingResponse, session_id: int, request_id: str):
    original = response.body_iterator

    async def stream():
        chunks = []
        saved = False
        try:
            async for chunk in original:
                text = chunk.decode() if isinstance(chunk, bytes) else chunk
                chunks.append(text)
                # Persist before advertising completion to the caller.
                if text == 'data: [DONE]\n\n':
                    with session_scope() as db:
                        db.get(ChatRequestReceipt, (session_id, request_id)).response = ''.join(chunks)
                        db.commit()
                    saved = True
                yield chunk
        finally:
            if not saved:
                # Never replay partial content as a successful completed answer.
                with session_scope() as db:
                    db.get(ChatRequestReceipt, (session_id, request_id)).response = (
                        'data: {"error":"The original request did not complete. Reload the chat to check its outcome before sending a new message."}\n\n'
                    )
                    db.commit()

    response.body_iterator = stream()
    return response
