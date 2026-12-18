"""Resumable same-origin event streams for individual investigations."""
import asyncio
import json
import re
import time

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from .db import TERMINAL

router = APIRouter()
MAX_CURSOR = 2**63 - 1


@router.get('/api/investigations/{identifier}/events')
def events(identifier: str, request: Request, after: int = Query(0, ge=0, le=MAX_CURSOR)):
    store = request.app.state.store
    header = request.headers.get('last-event-id')
    if header is not None:
        if not re.fullmatch(r'[0-9]{1,19}', header) or int(header) > MAX_CURSOR:
            raise HTTPException(400, 'Invalid Last-Event-ID.')
        after = int(header)
    first = store.get(identifier, after)
    if not first:
        raise HTTPException(404, 'Investigation not found.')

    async def stream():
        cursor, previous, item = after, {}, first
        last_sent = time.monotonic()
        yield 'retry: 1500\n\n'
        while request.state.session_active() and not await request.is_disconnected():
            if item:
                records = item.pop('events')
                if records:
                    cursor = records[-1]['id']
                # Initial state is complete even when resuming. Later frames are deltas.
                delta = {k: v for k, v in item.items() if previous.get(k) != v}
                delta['events'] = records
                terminal = item['status'] in TERMINAL
                name = 'done' if terminal else 'trace'
                yield f'id: {cursor}\nevent: {name}\ndata: {json.dumps(delta)}\n\n'
                if terminal:
                    return
                last_sent, previous = time.monotonic(), item
            elif time.monotonic() - last_sent >= 10:
                yield ': keep-alive\n\n'
                last_sent = time.monotonic()
            await asyncio.sleep(0.25)
            item = await asyncio.to_thread(store.get, identifier, cursor, previous['updated_at'])

    return StreamingResponse(stream(), media_type='text/event-stream',
                             headers={'X-Accel-Buffering': 'no', 'Cache-Control': 'no-store'})
