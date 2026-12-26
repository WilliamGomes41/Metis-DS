"""Short-lived, read-only permits for the annotation editors. No source text crosses this boundary."""
import asyncio
import hmac
import json
import os
import secrets
import threading
import time
from typing import Annotated, Literal
from urllib.parse import unquote

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from src import console_release_v1 as release, nox_knowledge_v1 as knowledge
from src.console.error_status import annotation_error_status
from src.console_error import ConsoleError
from src.console_presentation_v1 import COOKIE
from src.request_diagnostics_v1 import deployed_commit
from src.vorming import annotation_editor_read_v1 as editor, nox_transcription
from src.vorming.human_annotation_contract_v1 import DOCUMENT_ROLES, card_tasks

Identifier = Annotated[str, Field(min_length=1, max_length=256)]
Nonce = Annotated[str, Field(pattern=r'^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$')]
HEADERS = {'Cache-Control': 'private, no-store'}


class Target(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    operation: Literal['question', 'bind', 'accept', 'reject', 'search', 'document', 'sharing']
    question: Literal['definition', 'recommendation', 'factual_finding'] | None
    field: Identifier

    @model_validator(mode='after')
    def applicable(self):
        if self.operation == 'document':
            valid = self.field in DOCUMENT_ROLES
        elif not self.question:
            valid = False
        elif self.operation == 'sharing':
            valid = self.field == 'sharing'
        elif self.operation == 'question':
            valid = self.field == self.question
        else:
            valid = self.field in card_tasks(self.question) or (self.operation == 'bind' and self.field == 'core')
        if not valid:
            raise ValueError('Unavailable field')
        return self


class CardContext(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    route: Literal['/annotations']
    snapshot_id: Identifier
    annotation_id: Identifier
    revision: int = Field(ge=0)
    working_revision_id: Identifier
    generation: int = Field(ge=0)
    objects_revision: Identifier
    extraction_hash: Identifier
    normalization: Identifier


class Command(CardContext):
    action: Literal['findings', 'next', 'reason', 'recommendation', 'tree', 'view', 'preview', 'take', 'card']
    target: Target | None = None
    request_id: Nonce
    tab_id: Nonce
    context_id: Nonce
    selection_id: Nonce | None

    @model_validator(mode='after')
    def scoped(self):
        if (self.action == 'card') != (self.target is not None):
            raise ValueError('Unexpected target')
        return self


class Submission(BaseModel):
    receipt: bool = False
    cancel: bool = False
    model_config = ConfigDict(strict=True, extra='forbid')
    command: Command
    expires: int
    ticket: str = Field(pattern=r'^[0-9a-f]{64}$')


def binding_digest(session, account, command, expires):
    # A browser cannot substitute another tab, action or version between the
    # two requests. The permit grants no data access. Reauthorize at use.
    payload = ['nox-read-v1', deployed_commit(), account, expires, command.model_dump()]
    return hmac.digest(session.encode(), json.dumps(payload).encode(), 'sha256').hex()


def authorize(console, actor_id, command):
    target = command.target if isinstance(command, Command) else None
    expected_question = target.question if target and target.operation not in ('question', 'document') else None
    actual = editor.basis(console, actor_id=actor_id, snapshot_id=command.snapshot_id,
                          annotation_id=command.annotation_id, expected_objects_revision=command.objects_revision,
                          expected_question=expected_question,
                          required_class='beslisboom' if isinstance(command, Command) and command.action == 'tree' else 'richtlijn')
    return all(getattr(command, key) == value for key, value in actual.items())


def install(app, console, require):
    # Process-local by design. A restart or worker change fails closed.
    # Retain only the binding digest, deadline and allowed next step.
    grants = {}
    lock = threading.Lock()

    def issue(binding, expires, step):
        token = secrets.token_hex(32)
        with lock:
            if len(grants) >= 4096:
                now = time.time()
                for key in [key for key, (_, end, _) in grants.items() if end <= now]:
                    del grants[key]
                if len(grants) >= 4096:
                    return None
            grants[token] = (binding, expires, step)
        return dict(ticket=token, expires=expires)

    @app.post('/raad/transcriptie')
    async def transcript(request: Request):
        def reply(status, **body):
            return JSONResponse(body, status_code=status, headers=HEADERS)

        if (os.getenv('METIS_NOX_SPEECH') == '0' or not nox_transcription.enabled() or not request.cookies.get(COOKIE)
                or getattr(request.state, 'view_check_account', None) is not None
                or request.headers.get('x-nox') != 'annotations'):
            return reply(403)
        mime = request.headers.get('content-type')
        if mime not in ('audio/webm', 'audio/mp4'):
            return reply(415)
        context = request.headers.get('x-nox-context', '')
        if len(context) > 4096:
            return reply(413)
        try:
            actor = await asyncio.to_thread(require, request)
            command = CardContext.model_validate_json(unquote(context))
            account = actor['account_id']
            if not await asyncio.to_thread(authorize, console, account, command):
                return reply(409)
            audio = bytearray()
            async for part in request.stream():
                if len(audio) + len(part) > 512_000:
                    return reply(413)
                audio.extend(part)
            if not (audio.startswith(b'\x1aE\xdf\xa3') if mime == 'audio/webm' else audio[4:8] == b'ftyp'):
                return reply(422)
            text = await asyncio.to_thread(nox_transcription.transcribe, bytes(audio), mime)
            if (await asyncio.to_thread(require, request))['account_id'] != account:
                return reply(403)
            if not await asyncio.to_thread(authorize, console, account, command):
                return reply(409)
            return reply(200, text=text)
        except ValidationError:
            return reply(422)
        except ConsoleError as exc:
            return reply(annotation_error_status(exc.code, fallback=403))
        except (ValueError, OSError):
            return reply(502)

    @app.post('/raad/sessies')
    @app.post('/raad/opdrachten')
    async def read_command(request: Request):
        def reply(status, **body):
            return JSONResponse(body, status_code=status, headers=HEADERS)

        session = request.cookies.get(COOKIE)
        if (os.getenv('METIS_NOX_COMMANDS') == '0' or not session
                or getattr(request.state, 'view_check_account', None) is not None
                or request.headers.get('x-nox') != 'annotations'
                or request.headers.get('content-type') != 'application/json'):
            return reply(403)
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > 4096:
                return reply(413)
            raw.extend(part)
        try:
            actor = await asyncio.to_thread(require, request)
            account = actor['account_id']
            now = int(time.time())
            if request.scope['route'].path == '/raad/sessies':
                command = Command.model_validate_json(raw)
                expires = now + 60
                permit = issue(binding_digest(session, account, command, expires), expires, 'read')
                return reply(200, **permit) if permit else reply(503)
            submission = Submission.model_validate_json(raw)
            command = submission.command
            with lock:
                grant = grants.pop(submission.ticket, None)
            if not grant or not now < submission.expires <= now + 60:
                return reply(403)
            binding, expires, step = grant
            if expires != submission.expires or not hmac.compare_digest(
                    binding, binding_digest(session, account, command, expires)):
                return reply(403)
            if submission.cancel:
                return reply(200)
            if submission.receipt != (step == 'receipt'):
                return reply(403)
            if submission.receipt:
                result = await asyncio.to_thread(editor.current_receipt, console, actor_id=account,
                                                 snapshot_id=command.snapshot_id, annotation_id=command.annotation_id,
                                                 command_id=command.request_id)
                if time.time() >= expires:
                    return reply(403)
                return reply(200, result=result) if result else reply(409)
            if not await asyncio.to_thread(authorize, console, account, command):
                return reply(409)
            extra = {}
            if command.action in knowledge.PUBLIC:
                extra['source'] = await asyncio.to_thread(knowledge.explanation, release.ROOT, release.console_release(),
                                                          deployed_commit(), command.action)
            if time.time() >= expires:
                return reply(403)
            if command.action == 'card' and command.target.operation not in ('search', 'document', 'sharing'):
                extra['next'] = issue(binding, expires, 'confirm' if step == 'read' else 'receipt')
                if not extra['next']:
                    return reply(503)
            return reply(200, request_id=command.request_id, tab_id=command.tab_id,
                         context_id=command.context_id, action=command.action, **extra)
        except ValidationError:
            return reply(422)
        except ConsoleError as exc:
            return reply(annotation_error_status(exc.code, fallback=403))
