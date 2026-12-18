"""Optional Magi panel ordering; the pinned model is loaded locally on CPU."""
from functools import lru_cache
from pathlib import Path
import hashlib
import importlib
import os
import sys
import tempfile
import time
import types

import numpy as np

from . import perf_trace

ROOT=Path(__file__).resolve().parent.parent/'models/magi'
PANEL_WEIGHTS_SHA256='368bdc4363b8daecb29b524dbd607ab31546a92e4b0b25c819ad65594ffb540f'
PANEL_PREFIXES=('detection_transformer.','bbox_predictor.','class_labels_classifier.')
CHECKS={
 'model.safetensors':'b4f77488ed0205e8b74b7373850d06ab7661752688c5e4f28f35095931e97c14',
 'config.json':'d2bba2e467f12843c29837b70a1adf8d9da249107990647764da6f487db18454',
 'conditional_detr_utils.py':'867b539a5eb0596670a9747fb340bb4f3f106e0a1034c2dc8f94fee1067b84c7',
 'configuration_magi.py':'a86301226fc88cdd4a50ee339551f2824d9bfbde7444954622babe13cd6512b7',
 'modelling_magi.py':'b90e7324ac9b7b70ae43a60243b37a9aea2d445e942a62ff9b20307d33566e8f',
 'processing_magi.py':'deaf43ed10be7f3a37272cb3561e7fb6cdeb5b7e7b285e81a660156578d1f8ea',
 'utils.py':'25313e9745f9e37779eb1e643c8c7c24d943a303d29babfa08109575b047a62f',
}


def digest_file(path):
    from .runtime.resources import sha256_file
    return sha256_file(path)


def panel_weights():
    """Build a verified detector-only checkpoint once, then reuse it."""
    target=ROOT/'panels_only.safetensors'
    if target.is_file() and digest_file(target)==PANEL_WEIGHTS_SHA256:
        return target
    source=ROOT/'model.safetensors'
    if not source.is_file() or digest_file(source)!=CHECKS['model.safetensors']:
        raise RuntimeError('Thiếu/sai model Magi; chạy scripts/setup_heavy_assist.py')
    from safetensors import safe_open
    from safetensors.numpy import save_file
    with safe_open(source,framework='np') as f:
        tensors={name:f.get_tensor(name) for name in f.keys() if name.startswith(PANEL_PREFIXES)}
    fd,name=tempfile.mkstemp(prefix='.magi-panels-',suffix='.safetensors',dir=ROOT)
    os.close(fd)
    try:
        save_file(tensors,name)
        if digest_file(Path(name))!=PANEL_WEIGHTS_SHA256:
            raise RuntimeError('Không xác minh được trọng số Magi rút gọn')
        os.replace(name,target)
    finally:
        if os.path.exists(name):os.unlink(name)
    return target


_MAGI_STATS = {
    'loads': 0,
    'process_cold_starts': 0,
    'reloads_after_eviction': 0,
    'evictions': 0,
    'cache_hits': 0,
    'cache_misses': 0,
}


def magi_stats():
    """Return MAGI model load, eviction, and cache hit/miss counters."""
    info = _load_model.cache_info()
    return {
        **_MAGI_STATS,
        'cache_currsize': int(info.currsize),
    }


def reset_magi_stats():
    for key in _MAGI_STATS:
        _MAGI_STATS[key] = 0


@lru_cache(maxsize=1)
def _load_model():
    return _verified_model(roles=False)


@lru_cache(maxsize=1)
def _load_roles_model():
    return _verified_model(roles=True)


def _verified_model(*, roles):
    for filename,expected in CHECKS.items():
        if filename=='model.safetensors' and not roles:continue
        path=ROOT/filename
        if not path.is_file() or digest_file(path)!=expected:
            raise RuntimeError('Thiếu/sai model Magi; chạy scripts/setup_heavy_assist.py')
    os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
    from transformers import AutoConfig,AutoModel,logging
    import torch
    import matplotlib
    # Magi imports pyplot solely for visualization, not detection. Avoid
    # scanning all Photoshop fonts during a background inference worker.
    old={name:sys.modules.get(name) for name in ('matplotlib.pyplot','matplotlib.patches')}
    for name in old:sys.modules[name]=types.ModuleType(name)
    try:
        from .hardware import torch_thread_count
        logging.set_verbosity_error();torch.set_num_threads(torch_thread_count())
        config=AutoConfig.from_pretrained(str(ROOT),trust_remote_code=True,local_files_only=True)
        config.disable_ocr=True;config.disable_crop_embeddings=not roles
        config.detection_model_config.use_pretrained_backbone=False
        # Panel detection only needs the detector, box head and classifier.
        # The 2 GB checkpoint also contains OCR and crop-embedding weights;
        # never materialize those unused tensors for each scanned page.
        from safetensors import safe_open
        net=AutoModel.from_config(config,trust_remote_code=True)
        required = PANEL_PREFIXES
        if roles:
            required += ('crop_embedding_model.', 'is_this_text_a_dialogue.',
                         'character_character_matching_head.', 'text_character_matching_head.')
        with safe_open(ROOT/'model.safetensors' if roles else panel_weights(),framework='pt',device='cpu') as source:
            state={name:source.get_tensor(name)
                   for name in source.keys() if name.startswith(required)}
        info=net.load_state_dict(state,strict=False)
        missing=[name for name in info.missing_keys if name.startswith(required)]
        if missing or info.unexpected_keys:
            raise RuntimeError('Thiếu trọng số nhận diện Magi: '+str(missing[:3]))
        return net.eval()
    finally:
        for name,value in old.items():
            if value is None:sys.modules.pop(name,None)
            else:sys.modules[name]=value


def _clear_model_cache():
    if _load_model.cache_info().currsize > 0:
        _MAGI_STATS['evictions'] += 1
        if perf_trace.is_enabled():
            perf_trace.record_event(
                'magi_model_evict',
                evictions=_MAGI_STATS['evictions'],
                **perf_trace.sample_memory(include_system=False),
            )
    _load_model.cache_clear()
    _load_roles_model.cache_clear()


def model():
    before = _load_model.cache_info()
    was_cached = before.currsize > 0
    tracing = perf_trace.is_enabled()
    started = time.perf_counter() if tracing else 0.0
    net = _load_model()
    if was_cached:
        _MAGI_STATS['cache_hits'] += 1
        if tracing:
            perf_trace.record_event(
                'magi_model_load',
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                cache_hit=True,
                cache_miss=False,
                cold_start=False,
                reload_after_eviction=False,
                load_index=_MAGI_STATS['loads'],
                evictions=_MAGI_STATS['evictions'],
                cache_currsize=1,
                ok=True,
            )
    else:
        _MAGI_STATS['cache_misses'] += 1
        _MAGI_STATS['loads'] += 1
        is_reload = _MAGI_STATS['evictions'] > 0 or _MAGI_STATS['loads'] > 1
        is_cold = not is_reload
        if is_cold:
            _MAGI_STATS['process_cold_starts'] += 1
        else:
            _MAGI_STATS['reloads_after_eviction'] += 1
        if tracing:
            perf_trace.record_event(
                'magi_model_load',
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                cache_hit=False,
                cache_miss=True,
                cold_start=is_cold,
                reload_after_eviction=is_reload,
                load_index=_MAGI_STATS['loads'],
                evictions=_MAGI_STATS['evictions'],
                cache_currsize=1,
                ok=True,
                **perf_trace.sample_memory(include_system=True),
            )
    return net


model.cache_info = _load_model.cache_info
model.cache_clear = _clear_model_cache


def panels(rgb):
    import torch
    from transformers.image_transforms import center_to_corners_format
    tracing = perf_trace.is_enabled()
    started = time.perf_counter() if tracing else 0.0
    h,w=rgb.shape[:2]
    with torch.inference_mode():
        net=model()
        inputs=net.move_to_device(net.processor.preprocess_inputs_for_detection([rgb]))
        output=net._get_detection_transformer_output(**inputs)
        scores, boxes=net._get_predicted_bboxes_and_classes(output)
        scores,labels=scores.max(-1);scores=scores.sigmoid();labels=labels.long()
        boxes=center_to_corners_format(boxes)*torch.tensor([w,h,w,h],device=boxes.device)[None,None,:]
        indices=net.processor._get_indices_of_panels_to_keep(scores,labels,boxes,.2)[0]
        panel_boxes=boxes[0][indices]
        utils=importlib.import_module(net.processor.__class__.__module__.rsplit('.',1)[0]+'.utils')
        panel_boxes=panel_boxes[utils.sort_panels(panel_boxes)]
    boxes=[]
    for x1,y1,x2,y2 in panel_boxes.tolist():
        left=max(0,min(w,round(x1)));top=max(0,min(h,round(y1)))
        right=max(0,min(w,round(x2)));bottom=max(0,min(h,round(y2)))
        if right>left and bottom>top:boxes.append([left,top,right-left,bottom-top])
    if tracing:
        perf_trace.record_event(
            'magi_panels',
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            count=len(boxes),
            ok=True,
        )
    return boxes
