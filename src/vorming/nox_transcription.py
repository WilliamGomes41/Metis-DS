"""Opt-in transcription of a single held recording. No recording or transcript store."""
import json
import os
import secrets
from urllib.request import HTTPRedirectHandler, Request, build_opener


def enabled():
    return os.getenv('METIS_NOX_TRANSCRIPTION') == '1' and bool(os.getenv('OPENAI_API_KEY'))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def transcribe(audio: bytes, mime: str) -> str:
    boundary = secrets.token_hex(24)
    extension = {'audio/webm': 'webm', 'audio/mp4': 'mp4'}[mime]
    body = b''.join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        for key, value in [('model', 'gpt-4o-mini-transcribe'), ('language', 'nl')]
    )
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="command.{extension}"\r\n'
             f'Content-Type: {mime}\r\n\r\n').encode() + audio + f'\r\n--{boundary}--\r\n'.encode()
    request = Request('https://api.openai.com/v1/audio/transcriptions', body, headers={
        'Authorization': 'Bearer ' + os.environ['OPENAI_API_KEY'],
        'Content-Type': 'multipart/form-data; boundary=' + boundary,
    })
    with build_opener(_NoRedirect()).open(request, timeout=10) as response:
        result = json.loads(response.read(16384))
    text = result.get('text') if isinstance(result, dict) else None
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 120:
        raise ValueError('invalid transcription')
    return text.strip()
