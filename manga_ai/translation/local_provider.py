"""Opt-in loopback OpenAI-compatible text endpoint for locally managed models."""

from http.client import HTTPConnection, HTTPException
from ipaddress import ip_address
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

from .providers import API_DEADLINE_SECONDS, ProviderJSONError, ProviderResponseError, ProviderTimeoutError, _STOP_FINISH_REASONS, models_match


MAX_RESPONSE = 8 * 1024 * 1024


class LocalUnavailable(ValueError):
    pass


def endpoint(url):
    parsed = urlsplit(url)
    try:
        host = parsed.hostname
        if host == 'localhost':
            host = '127.0.0.1'
        loopback = ip_address(host).is_loopback
        port = parsed.port
    except (TypeError, ValueError):
        raise ValueError('Local provider requires a loopback HTTP endpoint') from None
    if (not loopback or parsed.scheme != 'http' or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or not port or parsed.path.rstrip('/') != '/v1'):
        raise ValueError('Local provider requires http://127.0.0.1:<port>/v1 or the loopback equivalent')
    return host, port


def _request(profile, resource, *, body=None, consume):
    host, port = endpoint(profile['base_url'])
    deadline = min(profile.get('_review_deadline', float('inf')), time.monotonic() + API_DEADLINE_SECONDS)
    cancelled = profile.get('_local_cancel')

    def remaining():
        if cancelled and Path(cancelled).exists():
            raise ValueError('Đã hủy')
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise ProviderTimeoutError('Local model exceeded the request deadline')
        return min(float(profile['timeout']), seconds)

    connection = HTTPConnection(host, port, timeout=remaining())
    try:
        # HTTPConnection performs no redirect handling and uses no proxy environment.
        connection.request('POST' if body is not None else 'GET', '/v1/' + resource, body=body,
                           headers={'Content-Type': 'application/json'})
        socket = connection.sock
        response = connection.getresponse()
        with response:
            if response.status != 200:
                if 300 <= response.status < 400:
                    raise ValueError('Local model redirect refused')
                raise ValueError(f'Local model HTTP {response.status}')

            def chunks():
                size = 0
                while not response.isclosed():
                    timeout = remaining()
                    if socket is not None:
                        socket.settimeout(timeout)
                    chunk = response.read1(min(65536, MAX_RESPONSE + 1 - size))
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_RESPONSE:
                        raise ProviderJSONError('Local model response exceeds size limit')
                    yield chunk

            return consume(chunks())
    except TimeoutError:
        raise ProviderTimeoutError('Local model timed out') from None
    except (OSError, HTTPException):
        raise LocalUnavailable('Local model endpoint unavailable') from None
    finally:
        connection.close()


def model_details(profile):
    def read(chunks):
        try:
            models = json.loads(b''.join(chunks))['data']
            if not isinstance(models, list):
                raise ValueError('Invalid data')
            result = []
            for item in models:
                if not isinstance(item, dict) or not isinstance(item.get('id'), str):
                    continue
                context = item.get('context_length')
                if type(context) is not int or context <= 0:
                    context = None
                result.append({'id': item['id'], 'context_length': context})
            return result
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProviderJSONError('Invalid local model listing') from None
    return _request(profile, 'models', consume=read)


def available_models(profile):
    return [item['id'] for item in model_details(profile)]


def inspect(base_url, model):
    models = model_details({'base_url': base_url, 'timeout': 5})
    return {'models': models, 'model_available': any(item['id'] == model for item in models),
            'status': 'READY' if any(item['id'] == model for item in models) else 'MODEL_REQUIRED'}



def _stream(chunks):
    pending = b''
    parts = []
    result = {}
    finish = None
    for chunk in chunks:
        lines = (pending + chunk).split(b'\n')
        pending = lines.pop()
        for line in lines:
            if not line.startswith(b'data:'):
                continue
            data = line[5:].strip()
            if data == b'[DONE]':
                return ''.join(parts), result, finish
            record = json.loads(data)
            if record.get('model'):
                result['model'] = record['model']
            if record.get('usage'):
                result['usage'] = record['usage']
            for choice in record.get('choices', []):
                if choice.get('index', 0) != 0:
                    continue
                content = choice.get('delta', {}).get('content')
                if content is not None:
                    parts.append(content)
                if choice.get('finish_reason'):
                    finish = choice['finish_reason']
    raise ProviderJSONError('Local streaming response ended without a completion marker')


def complete(profile, system, payload):
    if profile.get('_vision_images'):
        raise ValueError('Local model transport is currently text-only')
    model = profile['model']
    if not isinstance(model, str) or not re.fullmatch(r'[A-Za-z0-9_.:/@-]{1,160}', model):
        raise ValueError('Invalid local model identifier')
    mapping = None
    if profile.get('_compact_target_ids') or (isinstance(payload, dict) and 'output_ids' in payload):
        from .transport_ids import compact
        payload, mapping = compact(payload)
    content = json.dumps(payload, ensure_ascii=False)
    if len(system) + len(content) > int(profile.get('max_input_chars', 24000)):
        raise ValueError('Local model input exceeds profile character budget')
    streaming = profile.get('local_stream', False)
    body = {'model': model, 'messages': [{'role': 'system', 'content': system},
                                         {'role': 'user', 'content': content}],
            'max_tokens': int(profile['max_tokens']), 'stream': streaming}
    if profile.get('temperature') is not None:
        body['temperature'] = float(profile['temperature'])
    if profile.get('json_mode'):
        body['response_format'] = {'type': 'json_object'}
    if streaming:
        body['stream_options'] = {'include_usage': True}
    started = time.monotonic()

    def read(chunks):
        try:
            if streaming:
                return _stream(chunks)
            result = json.loads(b''.join(chunks))
            choice = result['choices'][0]
            return choice['message']['content'], result, choice.get('finish_reason')
        except (json.JSONDecodeError, UnicodeError, KeyError, IndexError, TypeError, AttributeError):
            raise ProviderJSONError('Invalid local model response') from None

    output, result, finish = _request(profile, 'chat/completions',
                                      body=json.dumps(body, ensure_ascii=False).encode(), consume=read)
    returned = result.get('model')
    if not returned or not models_match(model, returned):
        raise ProviderJSONError('Local model response does not identify the requested model')
    usage = result.get('usage')
    if isinstance(usage, dict):
        usage = {key: value for key, value in usage.items()
                 if key in ('prompt_tokens', 'completion_tokens', 'total_tokens')
                 and type(value) is int and value >= 0}
    meta = {'backend': 'local_openai_compatible', 'model_returned': returned, 'usage': usage if isinstance(usage, dict) else None,
            'latency_ms': round((time.monotonic() - started) * 1000), 'finish_reason': finish}
    if finish not in _STOP_FINISH_REASONS or not isinstance(output, str) or not output.strip():
        raise ProviderResponseError('Local model returned an incomplete translation', meta)
    if mapping is not None:
        from .transport_ids import restore
        try:
            output = restore(output, mapping)
        except ValueError as exc:
            raise ProviderJSONError(str(exc)) from exc
    return output, meta
