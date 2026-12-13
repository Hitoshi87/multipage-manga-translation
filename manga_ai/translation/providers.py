"""Explicit registry of translation transports; no dynamic code discovery."""
import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen, HTTPRedirectHandler, build_opener

API_DEADLINE_SECONDS = 160  # The Photoshop bridge waits 180 seconds per RPC.
DEFAULT_KEY_ENV = 'MANGA_TRANSLATION_API_KEY'
_BEARER = re.compile(r'(?i)\bbearer[ \t]+[A-Za-z0-9._~+/=-]+')


def redact_diagnostic(message, key=None):
    text = str(message)
    if key:
        text = text.replace(key, '[redacted]')
    return _BEARER.sub('Bearer [redacted]', text)


def is_payment_required(error):
    return bool(re.search(r'\bAPI HTTP 402\b', str(error)))


class ProviderResponseError(ValueError):
    def __init__(self, message, metadata):
        super().__init__(message)
        self.metadata = metadata


class ProviderTimeoutError(ValueError):
    pass


class ProviderJSONError(ValueError):
    pass


def key_file(name):
    """Per-user key file written by the Photoshop panel: ~/.manga_typesetter/<NAME>.key"""
    return Path.home() / '.manga_typesetter' / (str(name) + '.key')


def find_key(name):
    """API key from the environment first, then the user's key file; (key, source) or (None, None)."""
    value = os.environ.get(name)
    if value:
        return value, 'env'
    try:
        file = key_file(name)
        if file.is_file():
            text = file.read_text(encoding='utf8').strip()
            if text:
                return text, 'file'
    except OSError:
        pass
    return None, None


def key_status(name):
    """Whether a key is available and from where; never returns the key itself."""
    value, source = find_key(name)
    return {'present': bool(value), 'source': source, 'file': str(key_file(name))}


def _context_receipt(request, payload, settings):
    """Verify the text that was serialized for HTTP. Never persist headers or images."""
    from .series_context import check_delivery
    content = json.loads(request.data)['messages'][-1]['content']
    if isinstance(content, list):
        content = content[0]['text']
    sent = json.loads(content)
    if sent != payload:
        raise ValueError('Nội dung ngữ cảnh HTTP khác với yêu cầu đã duyệt')
    counts = check_delivery(sent, required=settings.get('require_context', False))
    canonical = json.dumps(sent, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    return {**counts, 'payload_sha256': hashlib.sha256(canonical).hexdigest(),
            'body_sha256': hashlib.sha256(request.data).hexdigest()}


class _NoImageRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def openai_compatible(profile, system, payload):
    mapping = None
    if (profile.get('_compact_target_ids') or 'output_ids' in payload) and not profile.get('_vision_images'):
        from .transport_ids import compact
        payload, mapping = compact(payload)
    key, _source = find_key(profile['key_env'])
    if not key:
        raise ValueError('Chưa có API key trong biến môi trường ' + profile['key_env'])
    content=json.dumps(payload,ensure_ascii=False)
    images=profile.get('_vision_images') or []
    if images:content=[{'type':'text','text':content}]+images
    body = {'model':profile['model'], 'messages':[{'role':'system','content':system},
            {'role':'user','content':content}], 'max_tokens':int(profile['max_tokens'])}
    if profile['json_mode']:
        body['response_format'] = {'type':'json_object'}
    temperature = profile.get('temperature', 0.2)  # low: the same name must come out the same on every run; None omits it
    if temperature is not None:
        body['temperature'] = float(temperature)
    thinking = profile['thinking']
    if thinking == 'adaptive_max':
        body['thinking'] = {'type': 'adaptive'}
        body['reasoning_effort'] = 'max'
    elif thinking != 'default':
        body['thinking'] = {'type': thinking}
    request = Request(profile['base_url'].rstrip('/') + '/chat/completions',
                      data=json.dumps(body,ensure_ascii=False).encode(),
                      headers={'Content-Type':'application/json','Authorization':'Bearer '+key}, method='POST')
    settings = profile.get('series_memory') or {}
    audit_scene = profile.get('scene_context') and 'target_ids' in payload.get('task', {})
    wire = (_context_receipt(request, payload, settings)
            if (settings.get('context_qa') or audit_scene) and 'segments' in payload else None)
    if wire and profile.get('scene_context'):
        wire['input_chars'] = len(system) + len(content if isinstance(content, str) else content[0]['text'])
    started = time.monotonic()
    review_deadline = profile.get('_review_deadline')
    deadline = review_deadline if review_deadline is not None else started + API_DEADLINE_SECONDS
    # The reviewer owns the retry so it can change the next request's payload.
    retries = 0 if review_deadline is not None else int(profile['retries'])
    send = build_opener(_NoImageRedirect()).open if images and profile.get('_reject_redirect') else urlopen
    for attempt in range(retries + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProviderTimeoutError('Đã hết thời gian thử API; tiếp tục nhóm sau')
        try:
            with send(request, timeout=min(int(profile['timeout']), max(1,remaining))) as response:
                status = getattr(response, 'status', None)
                chunks = []
                length = 0
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError('API response exceeded deadline')
                    try:
                        response.fp.raw._sock.settimeout(min(int(profile['timeout']), remaining))
                    except AttributeError:
                        pass
                    chunk = response.read1(min(65536, 8 * 1024 * 1024 + 1 - length))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    length += len(chunk)
                    if length > 8 * 1024 * 1024:
                        break
                raw = b''.join(chunks)
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError('Response API vượt giới hạn 8 MiB')
            try:
                result = json.loads(raw)
                choice = result['choices'][0]
            except (ValueError, KeyError, IndexError, TypeError):
                # A gateway can answer 200 with an error object or a truncated body.
                # Treat it as transient: retry, then report a readable message.
                detail = ''
                try:
                    err = json.loads(raw).get('error')
                    detail = ': ' + redact_diagnostic(err.get('message') if isinstance(err, dict) else err, key)[:120]
                except (ValueError, AttributeError, TypeError):
                    pass
                if attempt == retries:
                    raise ProviderJSONError('API trả dữ liệu không hợp lệ' + detail) from None
                choice = None
            if choice is None:
                delay = min(2 ** attempt, 4, max(0, deadline - time.monotonic()))
                if delay:
                    time.sleep(delay)
                continue
            # Some gateways return an outage notice as assistant content with
            # HTTP 200 and finish_reason=stop. It is not a translation failure.
            content = choice.get('message', {}).get('content')
            if isinstance(content, str) and content.strip().lower() == 'upstream temporarily unavailable, please retry.':
                raise ValueError('API upstream temporarily unavailable')
            meta = {'model_returned':result.get('model'), 'usage':result.get('usage'),
                    'latency_ms':round((time.monotonic()-started)*1000),
                    'finish_reason':choice.get('finish_reason')}
            if wire is not None:
                meta['wire_context'] = {**wire, 'http_status': status}
            if choice.get('finish_reason') != 'stop':
                raise ProviderResponseError('API trả kết quả chưa hoàn tất', meta)
            if mapping is not None:
                from .transport_ids import restore
                if wire is not None:
                    meta['wire_context']['target_map'] = mapping
                try:
                    content = restore(content, mapping)
                except ValueError as exc:
                    raise ProviderResponseError(str(exc), meta) from exc
            return content, meta
        except HTTPError as exc:
            if exc.code != 429 and exc.code < 500:
                raise ValueError('API HTTP ' + str(exc.code)) from None
            if attempt == retries:
                raise ValueError('API tạm thời lỗi HTTP ' + str(exc.code)) from None
        except (URLError, TimeoutError) as exc:
            if attempt == retries:
                if isinstance(exc, TimeoutError) or isinstance(getattr(exc, 'reason', None), TimeoutError):
                    raise ProviderTimeoutError('API hết thời gian phản hồi') from None
                raise ValueError('Không kết nối được API') from None
        if attempt < retries:
            delay = min(2 ** attempt, 4, max(0,deadline-time.monotonic()))
            if delay:time.sleep(delay)
    raise ValueError('API không phản hồi')



def local_openai_compatible(profile, system, payload):
    from .local_provider import complete
    return complete(profile, system, payload)


def select_hybrid(profile):
    """Choose a single route before dispatching dialogue. Probe sends no project data."""
    from .local_provider import LocalUnavailable, available_models
    local = {**profile, 'base_url': profile['local_base_url'], 'model': profile['local_model'],
             'timeout': min(int(profile['timeout']), 8), 'provider_kind': 'local_openai_compatible'}
    try:
        if local['model'] in available_models(local):
            return {**local, 'timeout': profile['timeout']}
    except (LocalUnavailable, ProviderTimeoutError):
        pass
    cancel = profile.get('_local_cancel')
    if cancel and Path(cancel).exists():
        raise ValueError('Đã hủy')
    if profile.get('allow_cloud_fallback') is not True:
        raise LocalUnavailable('MODEL_REQUIRED: local model unavailable; cloud fallback is off')
    return {**profile, 'provider_kind': 'openai_compatible'}


def hybrid_openai_compatible(profile, system, payload):
    return call(select_hybrid(profile), system, payload)


PROVIDERS = {'openai_compatible': openai_compatible,
             'local_openai_compatible': local_openai_compatible,
             'hybrid_openai_compatible': hybrid_openai_compatible}


def call(profile, system, payload):
    name=profile.get('provider_kind', 'openai_compatible')
    if name not in PROVIDERS:raise ValueError('Provider không được hỗ trợ: '+str(name))
    return PROVIDERS[name](profile, system, payload)
