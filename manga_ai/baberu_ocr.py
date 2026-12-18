"""Local Baberu ONNX inference, based on upstream Apache-2.0 onnx_infer.py."""

from .hardware import configure_worker_session_options
from .runtime import paths as runtime_paths
from .runtime.resources import sha256_file
from functools import lru_cache
from pathlib import Path
import json
import unicodedata

import numpy as np
from PIL import Image

ROOT=runtime_paths.model_path('baberu')
_DEFAULT_ROOT=ROOT
FILES={
 'onnx/vision_int4.onnx':'1967ecef502e4c1e1e7c512ea0a2e06396b39ded87a8a9cc77bd7db2e981a361',
 'onnx/decoder_prefill_int8.onnx':'187a59cb61d3870f1f97c9eb027eb34ff19d023fba801cda113a13870be0b724',
 'onnx/decoder_step_int8.onnx':'46640b0b3db77f0f0eef660bbe5dc9126a5e0fb49eb2786b2edba7b0371d9769',
 'tokenizer/vocab.json':'681de4eb83154a397af49e2ddae4705041b12a22e16fe00860b829e889e5f47c',
}


@lru_cache(maxsize=16)
def _model_sha256(path, identity):
    return sha256_file(path)


@lru_cache(maxsize=1)
def sessions():
    import onnxruntime as ort
    base=runtime_paths.resolve_override(ROOT,_DEFAULT_ROOT,lambda:runtime_paths.model_path('baberu'))
    for name,checksum in FILES.items():
        f=base/name
        try:
            stat = f.stat()
            identity = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_dev, stat.st_ino)
            valid = f.is_file() and _model_sha256(f, identity) == checksum
        except OSError:
            valid = False
        if not valid:
            raise RuntimeError('Thiếu Baberu OCR; chạy scripts/setup_assist_models.py')
    opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1
    opts.enable_cpu_mem_arena=False;opts.enable_mem_pattern=False
    configure_worker_session_options(opts)
    def load(name):return ort.InferenceSession(str(base/name),sess_options=opts,providers=['CPUExecutionProvider'])
    chars=json.loads((base/'tokenizer/vocab.json').read_text(encoding='utf8'))
    return load('onnx/vision_int4.onnx'),load('onnx/decoder_prefill_int8.onnx'),load('onnx/decoder_step_int8.onnx'),chars


from collections import OrderedDict
import hashlib
import threading

_MEAN = np.array([.485, .456, .406], np.float32)
_STD = np.array([.229, .224, .225], np.float32)
_PAST_NAMES = tuple(['past_k' + str(i) for i in range(6)] + ['past_v' + str(i) for i in range(6)])
_CROP_CACHE: OrderedDict = OrderedDict()
_CROP_CACHE_LOCK = threading.Lock()
_CROP_CACHE_MAX = 128


def clear_crop_cache():
    with _CROP_CACHE_LOCK:
        _CROP_CACHE.clear()


def read(rgb,max_tokens=160,*,cancel=None,token_costs=None,stats=None):
    """Decode text from a crop. Optionally populate token_costs (penalized) and stats (unpenalized)."""
    from .engine import check_cancel
    check_cancel(cancel)
    arr = np.ascontiguousarray(rgb)
    cache_key = (arr.shape, str(arr.dtype), int(max_tokens), hashlib.blake2b(arr, digest_size=16).digest())
    with _CROP_CACHE_LOCK:
        cached = _CROP_CACHE.get(cache_key)
        if cached is not None:
            _CROP_CACHE.move_to_end(cache_key)
    if cached is not None:
        text_c, costs_c, stats_c = cached
        if token_costs is not None:
            token_costs.extend(costs_c)
        if stats is not None:
            stats.update(stats_c)
        return text_c
    vis,pre,step,chars=sessions()
    image=Image.fromarray(arr).convert('RGB').resize((224,224),Image.Resampling.BICUBIC)
    x=np.asarray(image,dtype=np.float32)/255.0
    x=(x-_MEAN)/_STD
    emb=vis.run(['vision_embeds'],{'pixel_values':np.ascontiguousarray(x.transpose(2,0,1)[None])})[0]
    tok_arr=np.array([[1]],np.int64)
    pos_arr=np.array([[emb.shape[1]+1]],np.int64)
    out=pre.run(None,{'vision_embeds':emb,'input_ids':tok_arr})
    logits,past=out[0][0,-1].astype(np.float32,copy=True),out[1:]
    seen={1};tokens=[];costs=[];raw_costs=[];eos_cost=None;hit_max=False;rep_loop=False
    n_chars=len(chars)
    for step_i in range(max_tokens):
        if (step_i & 7) == 0:
            check_cancel(cancel)
        raw_logits = logits.copy()
        for tid in seen:
            v=logits[tid]
            logits[tid]=v*1.2 if v<0 else v/1.2
        if tokens:
            last=tokens[-1];ch=chars[last-4] if 4<=last<n_chars+4 else ''
            cap=12 if ch and ch not in 'ーｰ〜~' and unicodedata.category(ch)[0] in 'LN' else 16
            if len(tokens)>=cap and all(t==last for t in tokens[-cap:]):logits[last]=-np.inf
        token=int(np.argmax(logits))
        r64=raw_logits.astype(np.float64)
        rmax=float(np.max(r64))
        rcost=float(np.log(np.exp(r64-rmax).sum())-(float(r64[token])-rmax))
        if token==2:
            eos_cost=rcost
            break
        l64=logits.astype(np.float64)
        costs.append(float(np.log(np.exp(l64 - l64[token]).sum())))
        raw_costs.append(rcost)
        tokens.append(token);seen.add(token)
        # Break degenerate multi-token decoder cycles (e.g. 'ここで\n' repeated 4x).
        if len(tokens) >= 12:
            for period in range(2, min(11, len(tokens) // 4 + 1)):
                tail = tokens[-period:]
                if (tokens[-2*period:-period] == tail
                        and tokens[-3*period:-2*period] == tail
                        and tokens[-4*period:-3*period] == tail):
                    ch_tail = ''.join(chars[t-4] for t in tail if 4<=t<n_chars+4)
                    if ch_tail and not all(c in '.。・…ー〜~!?！？\n ' for c in ch_tail):
                        # Trim the 3 redundant repeated copies so output doesn't balloon.
                        del tokens[-3*period:]
                        del costs[-3*period:]
                        del raw_costs[-3*period:]
                        rep_loop = True
                        break
            if rep_loop:
                break
        if len(tokens)>=max_tokens:
            hit_max=True
            break
        tok_arr[0,0]=token
        feed={'input_ids':tok_arr,'position_ids':pos_arr}
        for nm, tensor in zip(_PAST_NAMES, past):
            feed[nm]=tensor
        out=step.run(None,feed);logits,past=out[0][0,-1].astype(np.float32,copy=True),out[1:]
        pos_arr[0,0]+=1
    check_cancel(cancel)
    text=''.join(chars[t-4] for t in tokens if 4<=t<n_chars+4)
    non_jis = 0
    for ch in text:
        if '\u4e00' <= ch <= '\u9fff':
            try:
                ch.encode('euc_jp')
            except UnicodeEncodeError:
                non_jis += 1
    st={
        'tokens': len(tokens),
        'hit_max_tokens': hit_max,
        'repetition_loop': rep_loop,
        'non_jis_kanji': non_jis,
        'eos_cost': eos_cost,
        'max_cost': max(costs) if costs else 0.0,
        'mean_cost': (sum(costs)/len(costs)) if costs else 0.0,
        'max_raw_cost': max(raw_costs) if raw_costs else 0.0,
        'mean_raw_cost': (sum(raw_costs)/len(raw_costs)) if raw_costs else 0.0,
    }
    with _CROP_CACHE_LOCK:
        _CROP_CACHE[cache_key]=(text, tuple(costs), st)
        if len(_CROP_CACHE)>_CROP_CACHE_MAX:
            _CROP_CACHE.popitem(last=False)
    if token_costs is not None:
        token_costs.extend(costs)
    if stats is not None:
        stats.update(st)
    return text
