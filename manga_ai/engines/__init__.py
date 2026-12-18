"""Trusted built-in clean engine registry; no arbitrary plugin code loading."""
from dataclasses import asdict, dataclass
from importlib import import_module
from pathlib import Path
from .contracts import normalize_result
from ..runtime import paths as runtime_paths

ROOT=Path(__file__).resolve().parents[2]
API_VERSION=1

@dataclass(frozen=True)
class EngineDescriptor:
    id: str
    version: str
    label: str
    required_models: tuple
    review_required: bool
    module: str
    callable_name: str

_ENGINES={
    'baseline':EngineDescriptor('baseline','baseline-1','Baseline',(),False,'manga_ai.engine','render_clean'),
    '1107':EngineDescriptor('1107','1107-shadow-0.5','1107 — nền chữ liên tục, kiểm tra clean',('models/balloon.onnx','models/comic_ctd.onnx','models/comic_text_int8.onnx','models/face/animeheadsv3.onnx'),True,'manga_ai.engine_1107','render'),
    'art_draft':EngineDescriptor('art_draft','art-draft-0.1','AI phục hồi nền — NHÁP CẦN KIỂM TRA',('models/comic_ctd.onnx','models/comic_text_int8.onnx','models/lama_manga.onnx','models/face/animeheadsv3.onnx'),True,'manga_ai.engine_art_draft','render'),
}


def list_engines():
    rows=[]
    for d in _ENGINES.values():
        row=asdict(d);row['api_version']=API_VERSION;row['missing_models']=[p for p in d.required_models if not runtime_paths.resolve_asset(p, ROOT).is_file()];row['ready']=not row['missing_models'];rows.append(row)
    from ..ui_capabilities import WORKFLOW_PRESETS, ui_features
    from ..hardware import default_volume_batch_size
    return {'api_version':API_VERSION,'engines':rows,'default':'baseline','ui_features':ui_features(),
            'default_batch_size': default_volume_batch_size(),
            'workflow_presets': {k: dict(v) for k, v in WORKFLOW_PRESETS.items()}}


def run_engine(engine_id, manifest, mapping, cancel=None, preview=False, version=None, *,
               experimental_p5=False, preserve_manifest=False):
    if engine_id not in _ENGINES:raise ValueError('Engine không tồn tại: '+str(engine_id))
    if not isinstance(experimental_p5, bool):
        raise ValueError('experimental_p5 phải là boolean.')
    if not isinstance(preserve_manifest, bool):
        raise ValueError('preserve_manifest phải là boolean.')
    if experimental_p5 and (engine_id != 'art_draft' or preview):
        raise ValueError('experimental_p5 chỉ hỗ trợ clean art_draft với preview=false.')
    d=_ENGINES[engine_id]
    if version is not None and version!=d.version:raise ValueError('Phiên bản engine không khớp: '+str(version)+'; cần '+d.version)
    missing=[p for p in d.required_models if not runtime_paths.resolve_asset(p, ROOT).is_file()]
    if missing:raise RuntimeError('Engine thiếu weights: '+', '.join(missing))
    handler=getattr(import_module(d.module),d.callable_name)
    if engine_id == 'baseline' and preserve_manifest:
        result=handler(manifest,mapping,cancel,preview,preserve_manifest=True)
    else:
        result=handler(manifest,mapping,cancel,preview)
    result=normalize_result(result,mapping)
    result.update(engine_id=d.id,version=d.version,engine_api_version=API_VERSION)
    if engine_id == '1107' and not preview:
        # 1) Plain white balloons & floating residual glyphs inside painted white balloons.
        from .white_fallback import apply as white_fallback
        from .art_fallback import apply as art_fallback
        selected={m['id'] for m in mapping if m.get('clean',True) and str(m.get('translation','')).strip()}
        white_fallback(result, manifest, selected)
        # 2) Selective LaMa fallback for remaining untouched textured/art-background text.
        art_fallback(result, manifest, selected, cancel=cancel)
        result=normalize_result(result,mapping)
    if not preview:
        # One Photoshop layer per cleaned bubble instead of a single page-wide layer.
        from ..clean_layers import attach_from_manifest
        attach_from_manifest(result, manifest, experimental_p5=experimental_p5)
        if result.get('geometry_clipped'):
            result = normalize_result(result, mapping)
        if experimental_p5:
            result['experimental_p5'] = True
    if preview:
        from .preview import preview_images
        result['images']=preview_images(result,manifest)
    return result
