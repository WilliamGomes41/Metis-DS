"""Shared redaction of operational telemetry and structured log fields."""
import re

_ASSIGNMENT_KEYS = (r'password|passwd|pwd|secret|client_secret|token|access_token|refresh_token|id_token|'
                    r'api[_-]?key|accountkey|sharedaccesskey|sharedaccesssignature|instrumentationkey|sig')
# Header-like keys: the whole value (to line end or closing quote) is secret, e.g. "Basic x", "a=b; c=d".
_HEADER_KEYS = (r'authorization|proxy-authorization|cookie|set-cookie|x-api-key|api-key|'
                r'ocp-apim-subscription-key|x-functions-key|x-ms-client-secret')
# Escaped delimiters (\" inside JSON strings) MOETEN NIET end the quoted value (Sherlock P1);
# an unterminated quoted value is redacted to line end (fail-closed).
# Line breaks inside a quoted value MOETEN NIET end it (multiline secrets, Sherlock P1);
# without a closing quote the rest of the text is redacted.
# A dangling escape at end of input MOET be consumed too (4293913967).
_QUOTED = r'"(?:\\[\s\S]?|[^"\\])*(?:"|\Z)|\'(?:\\[\s\S]?|[^\'\\])*(?:\'|\Z)'
# bytes / bytearray reprs (b'x', bytearray(b'x')) MOETEN be treated as quoted values (Sherlock P1 4293501888).
_VALUE_PREFIX = r'(?:bytearray\(\s*)?b?'
# Header keys in every form: hyphen or underscore, any prefix (HTTP_AUTHORIZATION, x-custom-api-key).
_HEADER_KEY_ANY = r'(?:[A-Za-z0-9]+[-_])*(?:' + _HEADER_KEYS.replace('-', '[-_]') + r')'
_SECRET_PATTERNS = (
    # header keys (optionally quoted, as in dict/JSON reprs): value to quote or line end
    re.compile(r'(?i)(?<![A-Za-z0-9_-])(["\']?' + _HEADER_KEY_ANY + r'["\']?)(\s*[=:]\s*)(?:' + _VALUE_PREFIX + r'(?:' + _QUOTED + r')|[^\r\n]+)'),
    # tuple-shaped header/credential pairs, (b'authorization', b'x') as in ASGI scopes and HTTP
    # clients: the comma separator and b-prefixes MOETEN be recognised (Sherlock P1 4291899701).
    re.compile(r'(?i)([\(\[]\s*b?["\'](?:' + _HEADER_KEY_ANY + r'|' + _ASSIGNMENT_KEYS + r')["\'])(\s*,\s*)'
               r'(?:' + _VALUE_PREFIX + r'(?:' + _QUOTED + r')|[^\s)\]]+)'),  # [ pairs too (4295084753)
    # credential assignments, quoted or unquoted values (password="x", {"password":"x"})
    re.compile(r'(?i)(["\']?\b(?:' + _ASSIGNMENT_KEYS + r')\b["\']?)(\s*[=:]\s*)(?:' + _VALUE_PREFIX + r'(?:' + _QUOTED + r')|[\{\[\(][^\r\n]*|[^\s;,&"\'}]+(?:[ \t]+(?![\w.-]+\s*[=:])[^\s;,&"\'}]+)*)'),  # spaces: to end of value, stop at the next key= (#661)  # container reprs: to line end (4294629122)
    # Standalone scheme credentials. Digest-style parameter lists (k="v", k=v) are consumed
    # completely (Sherlock P1). Any-case scheme + any token MOET be redacted; casing MAG NIET
    # decide (Metis 2026-10-16, fail-closed: 'basic flow' is redacted too).
    re.compile(r'(?i)\b(?:bearer|basic|digest|negotiate)\s+'
               r'[A-Za-z0-9_-]+\*?\s*=\s*(?:' + _QUOTED + r'|[^\s,]*)'
               r'(?:\s*,\s*[A-Za-z0-9_-]+\*?\s*=\s*(?:' + _QUOTED + r'|[^\s,]*))*'),  # k*= RFC 5987/7616, any spacing
    # any spacing, an '='/':' separator and quoted tokens (Metis 12:21 complete pass)
    re.compile(r'(?i)\b(?:bearer|basic|digest|negotiate)(?:\s+|\s*[=:]\s*)(?:' + _VALUE_PREFIX + r'(?:' + _QUOTED + r')|[A-Za-z0-9._~+/=-]+)'),
    re.compile(r'(?i)\b([a-z][a-z0-9+.-]*://)[^\s/:@]+:[^\s/@]+@'),
    re.compile(r'\bsk-[A-Za-z0-9_-]{8,}'),
    # Domain literals (user@[127.0.0.1], user@[IPv6:...]) MOETEN be redacted (Sherlock P2 4291899714).
    re.compile(r'(?:"(?:\\.|[^"\\\r\n])*"|(?<![\w.!#$%&\'*+/=?^`{|}~\u0080-\U0010ffff-])[\w.!#$%&\'*+/=?^`{|}~\u0080-\U0010ffff-]+)@\[[^\]\s]+\]'),
    # Quoted local parts ("john..doe"@example.org) MOETEN be redacted too (Sherlock P2).
    re.compile(r'"(?:\\.|[^"\\\r\n])*"@[\w-]+(?:\.[\w-]+)*\b'),  # zero-dot domains (localhost) too, 4293592622
    # Unicode-aware: SMTPUTF8 addresses (josé@example.com) MOETEN be redacted too (Sherlock P2).
    # Combining marks (jos\u0301e) MOETEN NIET split the local part (4294352280); any UTF-8
    # non-ASCII is atext under RFC 6531 (\U0001F600@example.com, 4296203827).
    re.compile(r'(?<![\w.!#$%&\'*+/=?^`{|}~\u0080-\U0010ffff-])[\w.!#$%&\'*+/=?^`{|}~\u0080-\U0010ffff-]+@[\w-]+(?:\.[\w-]+)*\b'),  # zero-dot domains (localhost) too, 4293592622
)

# A sensitive key MAG a prefix (x_api_key, http_authorization).
_SENSITIVE_KEY = re.compile(r'(?i)(?:[a-z0-9]+[_-])*(?:' + _ASSIGNMENT_KEYS + r'|' + _HEADER_KEYS.replace('-', '[-_]') + r')')  # x_functions_key (4294629096)


def redact(text):
    text = str(text)
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            text = pattern.sub(lambda m: m.group(1) + m.group(2) + '[REDACTED]', text)
        elif pattern.groups == 1:
            text = pattern.sub(lambda m: m.group(1) + '[REDACTED]@', text)
        else:
            text = pattern.sub('[REDACTED]', text)
    return text


def is_sensitive_key(key):
    if isinstance(key, (bytes, bytearray)):
        key = bytes(key).decode('utf-8', 'replace')
    return isinstance(key, str) and bool(_SENSITIVE_KEY.fullmatch(key))
