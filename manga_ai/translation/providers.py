"""Explicit registry of translation transports; no dynamic code discovery."""
import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen, HTTPRedirectHandler, build_opener

_STDLIB_URLOPEN = urlopen
_HYBRID_PROBE_CACHE: dict[tuple[str, str], tuple[float, bool]] = {}
_HYBRID_PROBE_TTL = 30.0
_STOP_FINISH_REASONS = frozenset(('stop', 'end_turn', 'STOP', 'END_TURN'))

API_DEADLINE_SECONDS = 160  # The Photoshop bridge waits 180 seconds per RPC.
DEFAULT_KEY_ENV = 'MANGA_TRANSLATION_API_KEY'
_BEARER = re.compile(r'(?i)\bbearer[ \t]+[A-Za-z0-9._~+/=-]+')


def redact_diagnostic(message, key=None):
    text = str(message)
    if key:
        if isinstance(key, (list, tuple, set, frozenset)):
            for item in key:
                if item:
                    text = text.replace(str(item), '[redacted]')
        else:
            text = text.replace(str(key), '[redacted]')
    return _BEARER.sub('Bearer [redacted]', text)


def collect_request_keys(request=None, project_path=None):
    """Collect active API key values (default + any custom key_env) for redaction."""
    envs = {DEFAULT_KEY_ENV}
    if isinstance(request, dict):
        ke = request.get('key_env')
        if isinstance(ke, str) and ke.isidentifier():
            envs.add(ke)
        prof = request.get('profile')
        if isinstance(prof, dict) and isinstance(prof.get('key_env'), str) and prof['key_env'].isidentifier():
            envs.add(prof['key_env'])
        project_path = project_path or request.get('project')
    if project_path:
        try:
            p = Path(project_path)
            if p.is_file() and p.stat().st_size <= 20_000_000:
                data = json.loads(p.read_text(encoding='utf-8'))
                for entry in data.get('profiles', ()):
                    vals = entry.get('values', entry) if isinstance(entry, dict) else {}
                    ke = vals.get('key_env') if isinstance(vals, dict) else None
                    if isinstance(ke, str) and ke.isidentifier():
                        envs.add(ke)
        except Exception:
            pass
    keys = []
    if isinstance(request, dict):
        for field in ('api_key', 'key'):
            raw_secret = request.get(field)
            if isinstance(raw_secret, str) and raw_secret.strip():
                keys.append(raw_secret.strip())
    for name in sorted(envs):
        try:
            val, _ = find_key(name)
            if val:
                keys.append(val)
        except ValueError:
            pass
    return keys


_ROUTING_TAGS = re.compile(r':(?:free|beta|extended|nitro|floor|online|exacto|thinking)$', re.I)
_SNAPSHOT_SUFFIX = re.compile(
    r'^(?:20\d{2}[-.]?\d{2}[-.]?\d{2}|\d{3,4}|latest|preview(?:-\d{2,4}(?:-\d{2})?)?|exp(?:-\d{2,4})?)$', re.I)


def _normalize_model_id(name):
    text = str(name).strip().casefold()
    if '/' in text:
        text = text.rsplit('/', 1)[-1]
    return _ROUTING_TAGS.sub('', text)


def models_match(requested, returned):
    """Check whether gateway-returned model matches requested (vendor prefix & date-snapshot safe)."""
    if not returned or not requested:
        return True
    req = _normalize_model_id(requested)
    ret = _normalize_model_id(returned)
    if req == ret:
        return True
    if ret.startswith(req + '-') and _SNAPSHOT_SUFFIX.fullmatch(ret[len(req) + 1:]):
        return True
    if req.startswith(ret + '-') and _SNAPSHOT_SUFFIX.fullmatch(req[len(ret) + 1:]):
        return True
    return False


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
    from ..runtime.paths import keys_dir
    text = str(name)
    if not text.isidentifier():
        raise ValueError('Tên biến API key không hợp lệ: ' + text[:64])
    return keys_dir() / (text + '.key')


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


_UNSUPPORTED_FIELD_HINT = re.compile(
    r'unknown|unrecognized|unsupported|extra[ _](?:field|input|forbidden)|not permitted|not allowed|invalid parameter|unexpected',
    re.I,
)


def _strip_unsupported_optional_params(body, err_text):
    """Strip optional provider parameters rejected with HTTP 400/422 by an OpenAI-compatible gateway."""
    if not err_text:
        return None, []
    lower = err_text.casefold()
    updated = dict(body)
    stripped = []
    if 'thinking' in updated and 'thinking' in lower:
        updated.pop('thinking', None)
        stripped.append('thinking')
    if 'reasoning_effort' in updated and ('reasoning_effort' in lower or 'reasoning' in lower):
        updated.pop('reasoning_effort', None)
        stripped.append('reasoning_effort')
    if 'response_format' in updated and ('response_format' in lower or 'json_object' in lower or 'json mode' in lower):
        updated.pop('response_format', None)
        stripped.append('response_format')
    if 'temperature' in updated and 'temperature' in lower:
        updated.pop('temperature', None)
        stripped.append('temperature')
    if 'max_tokens' in updated and 'max_completion_tokens' in lower:
        updated['max_completion_tokens'] = updated.pop('max_tokens')
        stripped.append('max_tokens->max_completion_tokens')
    # Allow pairing a vision draft model with a text-only review model seamlessly.
    msgs = updated.get('messages')
    if (isinstance(msgs, list) and msgs and isinstance(msgs[-1], dict)
            and isinstance(msgs[-1].get('content'), list)
            and any(tok in lower for tok in ('image_url', 'multimodal', 'vision', 'image input', 'does not support image', 'images are not supported'))):
        text_parts = [part.get('text', '') for part in msgs[-1]['content'] if isinstance(part, dict) and part.get('type') == 'text']
        if text_parts:
            new_msgs = list(msgs)
            new_msgs[-1] = {**msgs[-1], 'content': text_parts[0]}
            updated['messages'] = new_msgs
            stripped.append('vision_images')
    if not stripped and _UNSUPPORTED_FIELD_HINT.search(err_text):
        for key in ('thinking', 'reasoning_effort'):
            if key in updated:
                updated.pop(key, None)
                stripped.append(key)
    return (updated, stripped) if stripped else (None, [])


def openai_compatible(profile, system, payload):
    mapping = None
    if profile.get('_compact_target_ids') or 'output_ids' in payload:
        if not profile.get('_vision_images') or profile.get('_compact_with_vision'):
            from .transport_ids import AliasCollisionError, compact
            try:
                payload, mapping = compact(payload)
            except AliasCollisionError:
                if 'output_ids' in payload:
                    raise
                mapping = None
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
    base_url = str(profile['base_url']).rstrip('/')
    if profile.get('_enforce_https') and not base_url.startswith('https://'):
        raise ValueError('Endpoint cloud phải dùng https://')
    headers = {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key}
    settings = profile.get('series_memory') or {}
    audit_scene = profile.get('scene_context') and 'target_ids' in payload.get('task', {})
    def _build_request(req_body):
        req = Request(base_url + '/chat/completions',
                      data=json.dumps(req_body, ensure_ascii=False).encode(),
                      headers=headers, method='POST')
        receipt = (_context_receipt(req, payload, settings)
                   if (settings.get('context_qa') or audit_scene) and 'segments' in payload else None)
        if receipt and profile.get('scene_context'):
            receipt['input_chars'] = len(system) + len(content if isinstance(content, str) else content[0]['text'])
        return req, receipt

    request, wire = _build_request(body)
    started = time.monotonic()
    review_deadline = profile.get('_review_deadline')
    deadline = review_deadline if review_deadline is not None else started + API_DEADLINE_SECONDS
    # The reviewer owns the retry so it can change the next request's payload.
    retries = 0 if review_deadline is not None else int(profile['retries'])
    reject_redirect = bool(profile.get('_reject_redirect') or (images and base_url.startswith('https://')) or base_url.startswith('https://'))
    send = build_opener(_NoImageRedirect()).open if (reject_redirect and urlopen is _STDLIB_URLOPEN) else urlopen
    compat_retries = 0
    compat_stripped = []
    attempt = 0
    while attempt <= retries:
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
                attempt += 1
                continue
            # Some gateways return an outage notice as assistant content with
            # HTTP 200 and finish_reason=stop. It is not a translation failure.
            content = choice.get('message', {}).get('content')
            if isinstance(content, str) and content.strip().lower() == 'upstream temporarily unavailable, please retry.':
                raise ValueError('API upstream temporarily unavailable')
            meta = {'model_returned':result.get('model'), 'usage':result.get('usage'),
                    'latency_ms':round((time.monotonic()-started)*1000),
                    'finish_reason':choice.get('finish_reason')}
            if compat_stripped:
                meta['compat_stripped'] = list(compat_stripped)
            if wire is not None:
                meta['wire_context'] = {**wire, 'http_status': status}
            finish = choice.get('finish_reason')
            if finish not in _STOP_FINISH_REASONS:
                if finish == 'length':
                    raise ProviderResponseError(
                        'API trả kết quả bị cắt do vượt giới hạn max_tokens (finish_reason=length)', meta)
                raise ProviderResponseError('API trả kết quả chưa hoàn tất', meta)
            if not models_match(profile.get('model'), meta.get('model_returned')):
                # HTTP 200 with finish_reason=stop already consumed/billed tokens;
                # never burn extra paid retries on a deterministic model mismatch.
                raise ProviderResponseError(
                    f"API trả sai model: yêu cầu {profile.get('model')}, nhận {meta.get('model_returned')}", meta)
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
            detail = ''
            txt_err = ''
            retry_after = None
            try:
                raw_err = exc.read(1024)
                if raw_err:
                    txt_err = raw_err.decode('utf-8', errors='replace').strip()
                    detail = ': ' + redact_diagnostic(txt_err, key)[:160]
            except Exception:
                pass
            if exc.code in (400, 422) and compat_retries < 3:
                new_body, stripped = _strip_unsupported_optional_params(body, txt_err)
                if new_body is not None:
                    body = new_body
                    compat_stripped.extend(stripped)
                    compat_retries += 1
                    request, wire = _build_request(body)
                    continue
            try:
                ra = exc.headers.get('Retry-After') if exc.headers else None
                if ra is not None:
                    retry_after = float(ra)
            except (TypeError, ValueError):
                retry_after = None
            retryable_code = exc.code in (408, 429) or exc.code >= 500
            if not retryable_code:
                raise ValueError('API HTTP ' + str(exc.code) + detail) from None
            if attempt == retries:
                raise ValueError('API tạm thời lỗi HTTP ' + str(exc.code) + detail) from None
            if retry_after is not None and retry_after > 0:
                delay = min(retry_after, 15, max(0, deadline - time.monotonic()))
                if delay:
                    time.sleep(delay)
                attempt += 1
                continue
        except (URLError, TimeoutError) as exc:
            if attempt == retries:
                if isinstance(exc, TimeoutError) or isinstance(getattr(exc, 'reason', None), TimeoutError):
                    raise ProviderTimeoutError('API hết thời gian phản hồi') from None
                raise ValueError('Không kết nối được API') from None
        if attempt < retries:
            delay = min(2 ** attempt, 4, max(0,deadline-time.monotonic()))
            if delay:time.sleep(delay)
        attempt += 1
    raise ValueError('API không phản hồi')



def local_openai_compatible(profile, system, payload):
    from .local_provider import complete
    return complete(profile, system, payload)


def select_hybrid(profile):
    """Choose a single route before dispatching dialogue. Probe sends no project data."""
    from .local_provider import LocalUnavailable, available_models
    local = {**profile, 'base_url': profile['local_base_url'], 'model': profile['local_model'],
             'timeout': min(int(profile['timeout']), 8), 'provider_kind': 'local_openai_compatible'}
    use_cache = getattr(available_models, '__module__', '') == 'manga_ai.translation.local_provider' and not profile.get('_no_probe_cache')
    cache_key = (str(local['base_url']), str(local['model']))
    now_t = time.monotonic()
    local_ok = None
    if use_cache:
        cached = _HYBRID_PROBE_CACHE.get(cache_key)
        if cached and (now_t - cached[0]) < _HYBRID_PROBE_TTL:
            local_ok = cached[1]
    if local_ok is None:
        try:
            local_ok = local['model'] in available_models(local)
        except (LocalUnavailable, ProviderTimeoutError):
            local_ok = False
        if use_cache:
            _HYBRID_PROBE_CACHE[cache_key] = (now_t, local_ok)
    if local_ok:
        return {**local, 'timeout': profile['timeout']}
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
