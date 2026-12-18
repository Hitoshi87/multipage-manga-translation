"""Cheap local readiness checks for optional UI tools; never load/download weights."""
import os
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def ui_features(root=None, available=None):
    root = Path(root) if root is not None else ROOT
    available = available or (lambda name: find_spec(name) is not None)
    features = {}

    def feature(name, files=(), packages=()):
        missing = [p for p in files if not (root / p).is_file()]
        missing += ['package:' + p for p in packages if not available(p)]
        features[name] = {'ready': not missing, 'missing': missing}

    ctd = 'models/comic_ctd.onnx'
    text = 'models/comic_text_int8.onnx'
    koharu = 'models/koharu_layout.onnx'
    head = 'models/face/animeheadsv3.onnx'
    feature('scan_ai', ('models/balloon.onnx', text), ('onnxruntime',))
    feature('koharu', (koharu,), ('onnxruntime',))
    binary = 'Scripts/python.exe' if os.name == 'nt' else 'bin/python'
    feature('koharu_highres', ('models/koharu_highres/model.safetensors',
                               'models/koharu_highres/runtime/' + binary))
    feature('magi', tuple('models/magi/' + p for p in (
        'model.safetensors', 'config.json', 'conditional_detr_utils.py',
        'configuration_magi.py', 'modelling_magi.py', 'processing_magi.py', 'utils.py')),
        ('torch', 'transformers', 'safetensors', 'matplotlib'))
    feature('alignment', tuple('models/baberu/' + p for p in (
        'onnx/vision_int4.onnx', 'onnx/decoder_prefill_int8.onnx',
        'onnx/decoder_step_int8.onnx', 'tokenizer/vocab.json')) + (
        'models/e5/tokenizer.json', 'models/e5/model_qint8_avx512_vnni.onnx'),
        ('onnxruntime', 'tokenizers'))
    feature('font_qwen', ('.venv-qwen312/bin/python', 'models/qwen_vl/model.safetensors'))
    feature('mask_ctd', (ctd, text), ('onnxruntime',))
    feature('mask_mask', (ctd, text, 'models/comic_text_mask.pt'), ('onnxruntime', 'torch'))
    feature('mask_koharu', (ctd, text, koharu), ('onnxruntime',))
    feature('mask_hybrid', (ctd, text, koharu), ('onnxruntime',))
    feature('inpaint_lama', ('models/lama_manga.onnx',), ('onnxruntime',))
    feature('inpaint_aot', ('models/aot_manga.safetensors',), ('torch', 'safetensors'))
    feature('inpaint_white')
    feature('head_guard', (head,), ('onnxruntime',))
    return features


WORKFLOW_PRESETS = {
    'fast': {
        'label': 'Nhanh (scan chuẩn, dịch 1 lượt)',
        'detector': 'ai', 'layout': 'koharu', 'detail': 'standard', 'engine': 'baseline',
        'accel': 'auto', 'vision_mode': 'off', 'dialogue_review': False, 'group_size': 25,
        'context_segments': 6, 'max_input_chars': 24000, 'json_mode': True, 'temperature': 0.2,
    },
    'balanced': {
        'label': 'Cân bằng (HighRes, crop cận, review ngữ cảnh)',
        'detector': 'ai', 'layout': 'koharu', 'detail': 'koharu_highres', 'engine': 'baseline',
        'accel': 'auto', 'vision_mode': 'target_crop', 'dialogue_review': True, 'group_size': 20,
        'context_segments': 8, 'max_input_chars': 36000, 'json_mode': True, 'temperature': 0.2,
    },
    'quality': {
        'label': 'Chất lượng tối đa (HighRes, cả trang, art_draft, review + Story RAG)',
        'detector': 'ai', 'layout': 'koharu', 'detail': 'koharu_highres', 'engine': 'art_draft',
        'accel': 'auto', 'vision_mode': 'page', 'dialogue_review': True, 'group_size': 15,
        'context_segments': 12, 'max_input_chars': 48000, 'json_mode': True, 'temperature': 0.15,
        'story_mode': 'semantic', 'context_qa': True,
    },
}


PROFILE_PRESET_KEYS = frozenset({
    'vision_mode', 'dialogue_review', 'group_size', 'context_segments',
    'max_input_chars', 'json_mode', 'temperature',
})
MEMORY_PRESET_KEYS = frozenset({'story_mode', 'context_qa'})
SCAN_PRESET_KEYS = frozenset({'detector', 'layout', 'detail', 'accel'})


def workflow_preset(name):
    if name not in WORKFLOW_PRESETS:
        raise ValueError('Preset không hỗ trợ: ' + str(name))
    return dict(WORKFLOW_PRESETS[name])


def apply_preset_to_profile(name, profile=None, *, base_profile=None):
    """Merge workflow preset translation keys beneath explicit user overrides."""
    preset = workflow_preset(name)
    merged = dict(base_profile) if isinstance(base_profile, dict) else {}
    for key in PROFILE_PRESET_KEYS:
        if key in preset:
            merged[key] = preset[key]
    overrides = dict(profile) if isinstance(profile, dict) else {}
    mem_override = overrides.pop('series_memory', None)
    merged.update(overrides)
    if mem_override is False:
        merged['series_memory'] = False
    else:
        existing_mem = merged.get('series_memory') if isinstance(merged.get('series_memory'), dict) else None
        if isinstance(mem_override, dict) or existing_mem is not None:
            mem = dict(existing_mem or {})
            for key in MEMORY_PRESET_KEYS:
                if key in preset:
                    mem[key] = preset[key]
            if isinstance(mem_override, dict):
                mem.update(mem_override)
            merged['series_memory'] = mem
    return merged
