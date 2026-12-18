from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import platform
import os
import re
import subprocess
import sys
import time
import traceback
import uuid
from pathlib import Path

from .io import import_text, parse_translations, read_json, write_json, import_translation_folder
from . import perf_trace


def doctor():
    from .ocr_runtime import find_tesseract
    packages = {name: importlib.util.find_spec(module) is not None for name, module in
                (("numpy", "numpy"), ("opencv-python-headless", "cv2"),
                 ("Pillow", "PIL"), ("pytesseract", "pytesseract"))}
    executable = find_tesseract()
    languages = []
    if executable:
        try:
            result = subprocess.run([executable, "--list-langs"], capture_output=True, text=True, timeout=15)
            if result.returncode == 0:
                languages = [line.strip() for line in result.stdout.splitlines()[1:]]
        except (OSError, subprocess.TimeoutExpired):
            executable = None
    missing_langs = [v for v in ("eng", "jpn", "jpn_vert", "chi_sim", "chi_tra", "kor", "vie") if v not in languages]
    try:
        from .hardware import runtime_info
        hardware=runtime_info()
    except Exception as exc:
        hardware={'error':str(exc)}
    return {"platform": platform.platform(), "cpu": platform.machine(), "python": sys.version.split()[0], 'hardware':hardware,
            'ai': {'runtime': importlib.util.find_spec('onnxruntime') is not None,
                   'model': (Path(__file__).resolve().parent.parent/'models'/'balloon.onnx').is_file()},
            "executable": sys.executable, "venv": sys.prefix != sys.base_prefix,
            "packages": packages, "tesseract": executable, "languages": languages,
            "missing_languages": missing_langs, "unicode": "Tiếng Việt: Truyện tranh — Đường dẫn có dấu",
            "ready": all(packages.values()) and not missing_langs and sys.prefix != sys.base_prefix
                     and sys.version_info >= (3, 12)}


def dispatch(request):
    trace_override = request.get('perf_trace') if isinstance(request, dict) else None
    with perf_trace.use_trace_path(trace_override):
        if not perf_trace.is_enabled():
            return _dispatch_locked(request)
        t_wall = time.perf_counter()
        ctx_fields = {
            'operation': request.get('operation'),
            'request_id': request.get('request_id'),
            'run_id': request.get('run_id'),
            'page_id': request.get('page_id'),
            'group_id': request.get('group_id'),
        }
        lock_wait_ms = [0.0]
        ok = True
        error_type = None
        with perf_trace.trace_context(**ctx_fields):
            try:
                return _dispatch_locked(request, lock_wait_ms=lock_wait_ms)
            except Exception as exc:
                ok = False
                error_type = type(exc).__name__
                raise
            finally:
                wall_ms = (time.perf_counter() - t_wall) * 1000.0
                elapsed_ms = max(0.0, wall_ms - lock_wait_ms[0])
                perf_trace.record_event(
                    'backend_processing',
                    elapsed_ms=elapsed_ms,
                    wall_ms=wall_ms,
                    wait_ms=lock_wait_ms[0],
                    ok=ok,
                    error_type=error_type,
                    cache_stats=perf_trace.collect_cache_stats(),
                    **perf_trace.sample_memory(include_system=False),
                )


def _dispatch_locked(request, lock_wait_ms=None):
    # An orphaned worker can outlive a crashed Photoshop process. Serialize
    # all project requests until it finishes, including reads of its state.
    scope = request.get('worker_scope')
    if scope:
        from .project_lock import project_lock
        # Resolve the project before appending the suffix so aliases and a
        # symlink to the same project do not create separate worker locks.
        canonical_scope = Path(scope).expanduser().resolve()
        t0 = time.perf_counter() if lock_wait_ms is not None else 0.0
        with project_lock(str(canonical_scope) + '.workers', request.get('cancel')):
            if lock_wait_ms is not None:
                lock_wait_ms[0] += (time.perf_counter() - t0) * 1000.0
            return _dispatch_with_project_lock(request, lock_wait_ms=lock_wait_ms)
    return _dispatch_with_project_lock(request, lock_wait_ms=lock_wait_ms)


def _dispatch_with_project_lock(request, lock_wait_ms=None):
    project = request.get('project')
    operation = request.get('operation', '')
    if project and (
        str(operation).startswith('translation_')
        or str(operation).startswith('feedback_')
        or operation == 'scan_and_ocr_batch'
    ):
        from .project_lock import project_lock
        t0 = time.perf_counter() if lock_wait_ms is not None else 0.0
        with project_lock(project, request.get('cancel')):
            if lock_wait_ms is not None:
                lock_wait_ms[0] += (time.perf_counter() - t0) * 1000.0
            return _dispatch(request)
    return _dispatch(request)


def _dispatch(request):
    prev_accel = os.environ.get("MANGA_ACCEL")
    changed_accel = bool(request.get("accel"))
    if changed_accel:
        os.environ["MANGA_ACCEL"] = str(request["accel"]).lower()
    try:
        return _dispatch_inner(request)
    finally:
        if changed_accel:
            if prev_accel is None:
                os.environ.pop("MANGA_ACCEL", None)
            else:
                os.environ["MANGA_ACCEL"] = prev_accel


def _dispatch_inner(request):
    operation = request.get("operation")
    if operation == 'scan_and_ocr_batch':
        from .worker_daemon import scan_and_ocr_batch
        return scan_and_ocr_batch(request['project'], request['pages'], request['settings'], request.get('cancel'))
    if operation == "release_models":
        from .worker_daemon import release_models
        return release_models(request.get("keep_stage"), release_heavy_inpaint=bool(request.get("release_heavy_inpaint")))
    if operation == 'review_queue':
        from .report import review_queue
        return review_queue(request['project'], request['log'], request.get('state'))
    if operation == 'review_mark':
        from .report import mark_reviewed
        return {'marked': mark_reviewed(request['state'], request['keys'], request.get('status', 'done'))}
    if isinstance(operation, str) and operation.startswith('feedback_'):
        from . import feedback_importer
        if operation == 'feedback_discover':
            held_out = feedback_importer.protected_pages(path=request.get('held_out_path'))
            if request.get('batch_path'):
                batch = read_json(request['batch_path'])
                return {
                    'schema': 1,
                    'source': str(request['batch_path']),
                    'candidates': [feedback_importer.classify_cached_item(item, held_out)
                                  for item in batch.get('candidates') or []],
                    'conflicts': [feedback_importer.classify_cached_item(item, held_out)
                                  for item in batch.get('conflicts') or []],
                    'summary': batch.get('summary') or {
                        'candidate_queue': len(batch.get('candidates') or []),
                        'conflict_queue': len(batch.get('conflicts') or []),
                    },
                }
            if request.get('sidecars') is not None:
                return feedback_importer.discover_sidecar_candidates(
                    request['project'],
                    request['sidecars'],
                    series=request.get('series', ''),
                    volume=request.get('volume', ''),
                    edition=request.get('edition', 'default'),
                    held_out_pages=held_out,
                )
            return feedback_importer.discover_job_candidates(
                request['jobs'],
                request['projects_by_volume'],
                series=request.get('series', ''),
                edition=request.get('edition', 'default'),
                held_out_pages=held_out,
            )
        if operation == 'feedback_apply_decision':
            receipt_path = request.get('receipt_path')
            held_out_path = request.get('held_out_path') or feedback_importer.DEFAULT_EVAL_PAGES_PATH
            if receipt_path:
                return feedback_importer.apply_decision_with_receipt(
                    request['project'],
                    request['decision'],
                    receipt_path,
                    use_lock=False,
                    cancel=request.get('cancel'),
                    held_out_path=held_out_path,
                )
            return feedback_importer.apply_decision(
                request['project'],
                request['decision'],
                use_lock=False,
                cancel=request.get('cancel'),
                held_out_path=held_out_path,
            )
        if operation == 'feedback_reconcile':
            return feedback_importer.reconcile_receipts(request['project'], request['receipts'])
    if isinstance(operation, str) and operation.startswith('translation_'):
        from .translation import service
        action = operation[len('translation_'):]
        if action == 'local_models':
            from .translation.local_provider import inspect
            return inspect(request['base_url'], request.get('model'))
        if action == 'reference_propose' or action == 'reference_record':
            from .translation import reference_review
            return (reference_review.propose if action == 'reference_propose' else reference_review.record)(request)
        if action == 'memory':
            from .translation.memory_workbench import dispatch as memory_dispatch
            return memory_dispatch(request)
        if action == 'bilingual_overview':
            from .translation.bilingual import overview
            return overview(request['project'], request.get('run_id'))
        if action.startswith('address_'):
            from .translation import address_review
            if action == 'address_prepare':
                return address_review.prepare(request['project'], request['run_id'], request.get('profile'),
                                              request.get('rules'), request.get('group_size', 40))
            if action == 'address_status':
                return address_review.status(request['project'])
            if action == 'address_step':
                return address_review.step(request['project'], request.get('cancel'))
            if action == 'address_decide':
                return address_review.decide(request['project'], request['segment_id'], request['decision'])
            if action == 'address_decide_many':
                return address_review.decide_many(request['project'], request['segment_ids'], request['decision'])
            if action == 'address_export':
                return address_review.export(request['project'])
            if action == 'address_pdf_job':
                return address_review.pdf_job(request['project'], request['source_folder'])
        if action == 'profile':
            prof = request.get('profile') or {}
            if request.get('preset'):
                from .ui_capabilities import apply_preset_to_profile
                state = service.load(request['project'])
                base = state['profiles'][-1]['values'] if state.get('profiles') else None
                prof = apply_preset_to_profile(request['preset'], prof, base_profile=base)
            return service.save_profile(request['project'], prof)
        if action == 'preview_prompt':
            from .translation.prompts import compose, CORE
            return {'prompt': compose(request['profile']), 'core': CORE}
        if action == 'preset':
            from .translation.prompts import preset
            return preset(request['name'])
        if action == 'load':
            return service.load(request['project'])
        if action == 'stream_profile':
            state = service.load(request['project'])
            if not state['runs'] or not state['runs'][-1].get('streaming'):
                raise ValueError('Không tìm thấy lượt dịch theo luồng')
            return service.effective_profile(state, state['runs'][-1])['values']
        if action == 'stream_profile_compat':
            prof = request.get('profile') or {}
            if request.get('preset'):
                from .ui_capabilities import apply_preset_to_profile
                state = service.load(request['project'])
                base = state['profiles'][-1]['values'] if state.get('profiles') else None
                prof = apply_preset_to_profile(request['preset'], prof, base_profile=base)
            return service.stream_profile_compat(request['project'], prof)
        if action == 'resume_inventory':
            state = service.load(request['project'])
            return {'pages': [{'ordinal': page['ordinal'], 'page_id': page['page_id']} for page in state['pages']],
                    'streaming': bool(state['runs'] and state['runs'][-1].get('streaming'))}
        if action == 'index':
            return service.index_page(request['project'], request['manifest'], request['page_id'], request['ordinal'])
        if action == 'source':
            return service.edit_source(request['project'], request['segment_id'], request['text'], request.get('verified') is True, request.get('based_on','manual'))
        if action == 'verify_sources':
            return service.verify_sources(request['project'], page_ids=request.get('page_ids'),
                                          segment_ids=request.get('segment_ids'),
                                          editor=request.get('editor'),
                                          confirm=request.get('confirm', True))
        if action == 'ruby':
            return service.edit_ruby(request['project'],request['segment_id'],request['entries'],request.get('confirmed') is True)
        if action == 'exclude':
            return service.exclude_source(request['project'], request['segment_id'], request.get('excluded') is not False)
        if action == 'ocr_crop':
            return service.ocr_crop(request['project'], request['segment_id'], request.get('candidate') is True, request.get('cancel'))
        if action == 'ocr_suggest_batch':
            return service.ocr_suggest_batch(request['project'], request['segment_ids'], request.get('cancel'))
        if action == 'auto_ocr_page':
            return service.auto_ocr_page(request['project'],request['page_id'],request.get('cancel'))
        if action == 'visual_ocr_page':
            return service.visual_ocr_page(request['project'],request['page_id'],request.get('cancel'))
        if action == 'visual_ocr_batch':
            return service.visual_ocr_batch(request['project'], request['page_ids'], request.get('cancel'))
        if action == 'audit_ocr':
            return service.audit_ocr_sources(request['project'], request.get('page_ids'))
        if action == 'verify_page':
            return service.verify_page(request['manifest'], request['snapshot'])
        if action == 'verify_jpeg':
            from .volume_scan import verify_jpeg
            verify_jpeg(request['project'], request['page_id'], request['input'])
            return {'verified':True}
        if action == 'verify_snapshot':
            from .volume_scan import verify_snapshot
            verify_snapshot(request['project'], request['page_id'], request['input'])
            return {'verified':True}
        if action == 'prepare':
            return service.prepare(request['project'])
        if action == 'resume_or_prepare':
            return service.resume_or_prepare(request['project'])
        if action == 'preview_group':
            return service.preview_group(request['project'], request['run_id'], request['group_id'],
                                         semantic_terms=request.get('semantic_terms') is True)
        if action == 'autopilot':
            from .translation import autopilot
            def translate(before_last_group=None):
                return autopilot.autopilot(request['project'], request.get('run_id'), max_attempts=int(request.get('max_attempts',3)),
                    budget_seconds=request.get('budget_seconds'), auto_exclude=request.get('auto_exclude') is not False, cancel=request.get('cancel'),
                    max_page_ordinal=request.get('max_page_ordinal'), max_groups=request.get('max_groups'),
                    max_slice_attempts=request.get('max_slice_attempts'), retry_parked=request.get('retry_parked') is True,
                    ordered=request.get('ordered') is True, before_last_group=before_last_group,
                    fail_on_memory_unavailable=request.get('fail_on_memory_unavailable') is True,
                    force_new_run=request.get('force_new_run') is True)
            if request.get('scan_ahead') and request.get('ordered') is True:
                from .worker_daemon import with_scan_ahead
                return with_scan_ahead(request['project'], request['scan_ahead'], request.get('max_page_ordinal'),
                                       request.get('cancel'), translate)
            return translate()
        if action == 'review_queue':
            from .report import review_queue
            return review_queue(request['project'], request['log'], request.get('state'))
        if action == 'review_mark':
            from .report import mark_reviewed
            return {'marked': mark_reviewed(request['state'], request['keys'], request.get('status', 'done'))}
        if action == 'env_check':
            from .environment import check_auto_flow
            return check_auto_flow(key_env=request.get('key_env','MANGA_TRANSLATION_API_KEY'),
                                   skip_cloud_key=request.get('skip_cloud_key') is True)
        if action == 'key_status':
            from .translation.providers import key_status
            return key_status(request.get('key_env','MANGA_TRANSLATION_API_KEY'))
        if action == 'preflight_pick':
            from .preflight import pick_sample_pages
            return {'indices': pick_sample_pages(int(request['count']), int(request.get('k',3)))}
        if action == 'preflight_decide':
            from .preflight import decide, scorecard
            card = scorecard(request['pages'])
            return {'card': card, **decide(card, request['engine'], request.get('escalated') is True)}
        if action == 'report':
            from .report import build_report
            return build_report(request['project'], request['log'], request.get('out'), request.get('title','Báo cáo dịch truyện'))
        if action == 'cast_analyse':
            from .translation import cast
            result = cast.analyse(request['project'], int(request.get('page_limit', 6)), request.get('cancel'))
            cast.apply(request['project'])
            return result
        if action == 'cast_confirm':
            from .translation import cast
            return cast.set_status(request['project'], request['ids'], request.get('status', 'confirmed'))
        if action == 'cast_show':
            from .translation import cast
            state = service.load(request['project'])
            return {'cast': state.get('cast'), 'prompt': cast.render_prompt(state.get('cast'))}
        if action == 'auto_shorten':
            from .translation import shorten
            return shorten.auto_shorten(request['project'], request.get('run_id'), request.get('font_path'),
                budget_seconds=request.get('budget_seconds'), cancel=request.get('cancel'), page_ids=request.get('page_ids'),
                max_pages_per_call=request.get('max_pages_per_call'))
        if action == 'estimate':
            from .translation import autopilot
            return autopilot.estimate(request['project'], request.get('run_id'),
                                      preset=request.get('preset'), profile_override=request.get('profile'))
        if action == 'auto_exclude':
            from .translation import triage
            return triage.auto_exclude(request['project'], dry_run=request.get('dry_run') is True)
        if action == 'run_group':
            return service.run_group(request['project'], request['run_id'], request['group_id'], request.get('cancel'))
        if action in ('visual_qa_preview', 'visual_qa'):
            from .translation import visual_qa
            return visual_qa.review(request)
        if action == 'review_group':
            return service.review_group(request['project'], request['run_id'], request['group_id'], request.get('cancel'))
        if action == 'repair_quote':
            return service.repair_quote_group(request['project'],request['run_id'],request['group_id'],request.get('cancel'))
        if action == 'repair_slip':
            return service.repair_slip_group(request['project'],request['run_id'],request['group_id'],request.get('cancel'))
        if action == 'accept':
            return service.accept(request['project'], request['run_id'], request['edits'])
        if action == 'approve_lettering':
            return service.approve_lettering(request['project'],request['run_id'],request['segment_id'],request['text'])
        if action == 'mapping':
            return service.export_mapping(
                request['project'], request['run_id'],
                include_context_fonts=request.get('include_context_fonts') is True,
            )
        if action in ('output_preflight', 'output_inspect', 'output_publish', 'output_checkpoint',
                      'output_bind', 'output_desktop_project', 'output_saved_draft'):
            from .translation import output_integrity
            return {
                'output_preflight': output_integrity.preflight,
                'output_inspect': output_integrity.inspect,
                'output_publish': output_integrity.publish,
                'output_checkpoint': output_integrity.checkpoint,
                'output_bind': output_integrity.bind,
                'output_desktop_project': output_integrity.desktop_project,
                'output_saved_draft': output_integrity.saved_draft,
            }[action](request)
        if action == 'draft_mapping':
            return service.export_mapping(
                request['project'], request['run_id'], draft=True,
                page_ids=request.get('page_ids'),
                include_context_fonts=request.get('include_context_fonts') is True,
            )
        raise ValueError('Thao tác dịch không được hỗ trợ: ' + action)
    if operation == "doctor":
        return doctor()
    if operation == "import":
        if Path(request['path']).is_dir():
            return import_translation_folder(request['path'])
        text = import_text(request["path"])
        return {"text": text, **parse_translations(text)}
    if operation == "translations":
        return parse_translations(request.get("text", ""))
    if operation == "preview":
        from .engine import preview_review
        return preview_review(request["data"], request["folder"], request.get("selected"), request.get("clean_preview"))
    if operation == "title_contours":
        from .title_redraw import title_contours
        return title_contours(request["input"], request["bounds"], request.get("cancel"))
    if operation == "cover_redraw":
        from .cover_redraw import redraw_cover
        return redraw_cover(request["input"], request["bounds"], request["out"], request.get("cancel"))
    if operation == "advanced_redraw":
        from .advanced_redraw import redraw_hard_region
        if not isinstance(request.get("input"), str) or not request["input"].strip():
            raise ValueError("Thiếu đường dẫn ảnh input cho advanced_redraw")
        if not isinstance(request.get("out"), str) or not request["out"].strip():
            raise ValueError("Thiếu thư mục đầu ra out cho advanced_redraw")
        if "bounds" not in request:
            raise ValueError("Thiếu tọa độ vùng bounds cho advanced_redraw")
        mode = request.get("mode", "auto")
        if not isinstance(mode, str):
            raise ValueError("mode phải là chuỗi hợp lệ")
        return redraw_hard_region(
            request["input"],
            request["bounds"],
            request["out"],
            mode=mode,
            protect_line_art=request.get("protect_line_art", True) is not False,
            allow_ai_lama=request.get("allow_ai_lama", True) is not False,
            cancel=request.get("cancel"),
        )
    if operation == "sfx_scan_page":
        from . import context_font_selector, sfx_engine
        image_path, manifest_path, manifest, bubble_boxes = _resolve_image_and_manifest(request)
        save_manifest = bool(request.get("save_manifest", False))
        if save_manifest and manifest_path is None:
            raise ValueError("save_manifest=True yêu cầu truyền manifest")
        raw_min_area = request.get("min_area", 180)
        if raw_min_area is None:
            raw_min_area = 180
        if isinstance(raw_min_area, bool) or not isinstance(raw_min_area, (int, float)):
            raise ValueError("min_area phải là số nguyên >= 1")
        min_area = int(raw_min_area)
        if min_area < 1:
            raise ValueError("min_area phải >= 1")
        available_fonts = request.get("available_fonts") or ()
        style_profile = request.get("style_profile")
        items = sfx_engine.scan_page_sfx(image_path, bubble_boxes=bubble_boxes, min_area=min_area)
        for item in items:
            trans = item.get("translation") if isinstance(item.get("translation"), dict) else {}
            vi_text = str(item.get("vi") or item.get("vi_sfx") or trans.get("vi_sfx") or "")
            jp_text = str(item.get("jp") or item.get("raw_ocr") or "")
            item["font_recommendation"] = context_font_selector.recommend_sfx_font(
                item,
                text_vi=vi_text,
                text_jp=jp_text,
                available_fonts=available_fonts,
                style_profile=style_profile,
            )
        if save_manifest:
            manifest["sfx_regions"] = []
            for item in items:
                sfx_engine.upsert_sfx_region(manifest, item)
            write_json(manifest_path, manifest)
            items = manifest["sfx_regions"]
            return {"sfx_regions": items, "manifest": str(manifest_path), "saved": True}
        return {"sfx_regions": items}
    if operation == "sfx_translate":
        from . import context_font_selector, sfx_engine
        jp = request.get("jp")
        if not isinstance(jp, str):
            raise ValueError("Thiếu chuỗi tiếng Nhật jp cho sfx_translate")
        context_hint = str(request.get("context_hint") or "")
        box = request.get("box")
        if box is not None:
            if not isinstance(box, (list, tuple)) or len(box) != 4 or any(
                isinstance(v, bool) or not isinstance(v, (int, float)) for v in box
            ):
                raise ValueError("box phải có 4 số [x, y, w, h]")
            box = [int(round(v)) for v in box]
        visual_style = str(request.get("visual_style") or "")
        available_fonts = request.get("available_fonts") or ()
        style_profile = request.get("style_profile")
        translated = sfx_engine.translate_sfx_jp(jp, context_hint=context_hint)
        sfx_meta = {
            "recommended_font_role": translated.get("recommended_font_role"),
            "visual_style": visual_style,
            "fill_color": translated.get("fill_color"),
            "stroke_color": translated.get("stroke_color"),
        }
        if box is not None:
            sfx_meta["box"] = box
        font_rec = context_font_selector.recommend_sfx_font(
            sfx_meta,
            text_vi=translated.get("vi_sfx", ""),
            text_jp=jp,
            visual_style=visual_style,
            available_fonts=available_fonts,
            style_profile=style_profile,
        )
        return {**translated, "font_recommendation": font_rec}
    if operation == "sfx_upsert_region":
        from . import context_font_selector, sfx_engine
        from .io import validate_manifest
        raw_manifest = request.get("manifest")
        if not isinstance(raw_manifest, str) or not raw_manifest.strip():
            raise ValueError("Thiếu đường dẫn manifest cho sfx_upsert_region")
        manifest_path = Path(raw_manifest).expanduser().resolve()
        if not manifest_path.is_file():
            raise ValueError(f"Không tìm thấy manifest: {manifest_path}")
        manifest = validate_manifest(read_json(manifest_path))
        sfx_region = request.get("sfx_region")
        if not isinstance(sfx_region, dict):
            raise ValueError("sfx_region phải là dict hợp lệ")
        entry = dict(sfx_region)
        jp_text = str(entry.get("jp") or entry.get("raw_ocr") or "")
        trans = entry.get("translation") if isinstance(entry.get("translation"), dict) else None
        if jp_text and trans is None and "vi_sfx" not in entry and "vi" not in entry:
            trans = sfx_engine.translate_sfx_jp(jp_text, context_hint=str(entry.get("redraw_difficulty") or ""))
            entry["translation"] = trans
            if trans.get("vi_sfx"):
                entry["vi_sfx"] = trans["vi_sfx"]
        vi_text = str(entry.get("vi") or entry.get("vi_sfx") or (trans.get("vi_sfx") if isinstance(trans, dict) else "") or "")
        if request.get("available_fonts") is not None or request.get("style_profile") is not None or "font_recommendation" not in entry:
            entry["font_recommendation"] = context_font_selector.recommend_sfx_font(
                entry,
                text_vi=vi_text,
                text_jp=jp_text,
                available_fonts=request.get("available_fonts") or (),
                style_profile=request.get("style_profile"),
            )
        updated = sfx_engine.upsert_sfx_region(manifest, entry)
        bubble_boxes = request.get("bubble_boxes")
        if bubble_boxes is None:
            bubble_boxes = [
                r["box"] for r in manifest.get("regions", [])
                if isinstance(r, dict) and isinstance(r.get("box"), list) and len(r["box"]) == 4
            ]
        page_size = request.get("page_size")
        if page_size is not None:
            if (isinstance(page_size, dict) and "width" in page_size and "height" in page_size
                    and not isinstance(page_size["width"], bool) and not isinstance(page_size["height"], bool)):
                pw, ph = int(page_size["width"]), int(page_size["height"])
            elif (isinstance(page_size, (list, tuple)) and len(page_size) == 2
                    and not isinstance(page_size[0], bool) and not isinstance(page_size[1], bool)):
                pw, ph = int(page_size[0]), int(page_size[1])
            else:
                raise ValueError("page_size phải là [width, height] hoặc {width, height}")
            if pw < 1 or ph < 1:
                raise ValueError("page_size phải có kích thước dương")
            shape_or_img = (ph, pw)
        else:
            orig_img = manifest_path.parent / "original.png"
            shape_or_img = orig_img if orig_img.is_file() else (int(manifest["height"]), int(manifest["width"]))
        placement = sfx_engine.plan_sfx_placement(
            updated,
            shape_or_img,
            bubble_boxes=bubble_boxes,
            mode=request.get("mode"),
        )
        write_json(manifest_path, manifest)
        return {
            "sfx_region": updated,
            "placement": placement,
            "sfx_regions": manifest["sfx_regions"],
            "manifest": str(manifest_path),
        }
    if operation == "header_menu_detect":
        from . import header_menu_assist
        image_path, manifest_path, manifest, bubble_boxes = _resolve_image_and_manifest(request)
        save_manifest = bool(request.get("save_manifest", False))
        if save_manifest and manifest_path is None:
            raise ValueError("save_manifest=True yêu cầu truyền manifest")
        m_regions = request.get("manifest_regions")
        if m_regions is None and manifest is not None:
            m_regions = manifest.get("regions")
        detected = header_menu_assist.detect_header_menu_regions(
            image_path,
            bubble_boxes=bubble_boxes,
            manifest_regions=m_regions,
        )
        if save_manifest:
            header_menu_assist.upsert_header_regions(manifest, detected["header_regions"])
            write_json(manifest_path, manifest)
            return {**detected, "manifest": str(manifest_path), "saved": True}
        return detected
    if operation == "context_font_recommend":
        from . import context_font_selector
        kind = str(request.get("kind") or "dialogue").strip().lower()
        if kind not in ("dialogue", "sfx"):
            raise ValueError("kind chỉ hỗ trợ 'dialogue' hoặc 'sfx'")
        region = request.get("region")
        if region is not None and not isinstance(region, dict):
            raise ValueError("region phải là dict hoặc null")
        text_vi = str(request.get("text_vi") or "")
        text_jp = str(request.get("text_jp") or "")
        available_fonts = request.get("available_fonts") or ()
        style_profile = request.get("style_profile")
        if kind == "sfx":
            return context_font_selector.recommend_sfx_font(
                region,
                text_vi=text_vi,
                text_jp=text_jp,
                visual_style=str(request.get("visual_style") or ""),
                available_fonts=available_fonts,
                style_profile=style_profile,
            )
        page_height = request.get("page_height", 1440)
        try:
            page_height = float(page_height)
        except (TypeError, ValueError) as exc:
            raise ValueError("page_height phải là số hợp lệ") from exc
        if page_height <= 0:
            raise ValueError("page_height phải lớn hơn 0")
        return context_font_selector.recommend_dialogue_font(
            region,
            text_vi=text_vi,
            text_jp=text_jp,
            flags=request.get("flags") or (),
            available_fonts=available_fonts,
            style_profile=style_profile,
            page_height=page_height,
        )
    if operation == "bubble_learning_summary":
        from . import engine_learning
        raw_store = request.get("store_path")
        store_p = Path(raw_store).expanduser().resolve() if isinstance(raw_store, str) and raw_store.strip() else None
        store = engine_learning.load_store(store_p)
        info = engine_learning.summary(store_p)
        info["archetypes"] = list(engine_learning.BUBBLE_ARCHETYPES)
        info["archetype_priors"] = {
            arch: engine_learning.recommend_archetype_priors(store, arch)
            for arch in engine_learning.BUBBLE_ARCHETYPES
        }
        return info
    if operation == "model_preview":
        from .model_preview import preview
        return preview(request['input'], request['out'], request['method'], bool(request.get('lama')), request.get('cancel'), bool(request.get('protect_faces')), request.get('inpaint'))
    if operation == "model_batch_clean":
        from .model_preview import batch_clean
        return batch_clean(request['manifest'], request['mapping'], request['method'], bool(request.get('lama')), request.get('cancel'), bool(request.get('protect_faces')), request.get('inpaint'))
    if operation == 'region_shadow_preview':
        from .experimental_region_preview import preview_region
        return preview_region(request['manifest'], request['region_id'])
    if operation == "alignment_suggest":
        from .alignment_assist import suggest
        return suggest(request['manifest'], request['translations'], request.get('cancel'))
    if operation == "font_suggest":
        from .font_assist import suggest_font
        return suggest_font(request['manifest'],request['region_id'],request.get('text',''),request.get('cancel'))
    if operation == "scan":
        from .engine import analyse
        preset_cfg = {}
        if request.get('preset'):
            from .ui_capabilities import workflow_preset
            preset_cfg = workflow_preset(request['preset'])
        if 'accel' not in request and preset_cfg.get('accel'):
            os.environ['MANGA_ACCEL'] = preset_cfg['accel']
        lang = request.get("lang") if request.get("lang") is not None else preset_cfg.get("lang", "eng")
        default_psm = preset_cfg.get("psm", 5 if lang == "jpn_vert" else 11) if "lang" not in request else (5 if lang == "jpn_vert" else 11)
        psm = int(request["psm"]) if request.get("psm") is not None else int(default_psm)
        return analyse(request["input"], request["out"], lang,
                       request.get("rtl", True), psm, request.get("cancel"),
                       request.get('detector', preset_cfg.get('detector', 'opencv')),
                       request.get('layout', preset_cfg.get('layout', 'opencv')),
                       request.get('detail', preset_cfg.get('detail', 'standard')),
                       skip_tesseract=request.get('skip_tesseract') is True)
    if operation == 'inspect_input_memory':
        from .input_memory import inspect_inputs
        return {'items': inspect_inputs(request['paths'], int(request.get('requested_channels', 0)))}
    if operation == 'list_presets':
        from .ui_capabilities import ENTRYPOINT_DEFAULTS, WORKFLOW_PRESETS
        return {'presets': {k: dict(v) for k, v in WORKFLOW_PRESETS.items()}, 'default': 'balanced',
                'entrypoint_defaults': ENTRYPOINT_DEFAULTS}
    if operation == 'get_preset':
        from .ui_capabilities import workflow_preset
        return {'name': request['name'], 'preset': workflow_preset(request['name'])}
    if operation == 'desktop_environment':
        return desktop_environment(fonts=request.get('fonts'))
    if operation == 'list_engines':
        from .engines import list_engines
        return list_engines()
    if operation == 'run_engine':
        from .engines import run_engine
        engine_id = request.get('engine_id')
        if engine_id is None and request.get('preset'):
            from .ui_capabilities import workflow_preset
            engine_id = workflow_preset(request['preset'])['engine']
        return run_engine(
            engine_id, request['manifest'], request['mapping'], request.get('cancel'),
            request.get('preview', False), request.get('engine_version'),
            experimental_p5=request.get('experimental_p5', False),
            preserve_manifest=request.get('preserve_manifest', False))
    if operation == "clean":
        from .engine import render_clean
        return render_clean(request["manifest"], request["mapping"], request.get("cancel"), request.get("preview", False))
    if operation == "clean_1107":
        from .engine_1107 import render
        return render(request['manifest'], request['mapping'], request.get('cancel'), request.get('preview', False))
    raise ValueError("Thao tác không được hỗ trợ: " + str(operation))


def _resolve_image_and_manifest(request):
    """Resolve (image_path, manifest_path, manifest, bubble_boxes) for page-level tools."""
    from .io import validate_manifest
    manifest_path = None
    manifest = None
    raw_manifest = request.get("manifest")
    if isinstance(raw_manifest, str) and raw_manifest.strip():
        manifest_path = Path(raw_manifest).expanduser().resolve()
        if not manifest_path.is_file():
            raise ValueError(f"Không tìm thấy manifest: {manifest_path}")
        manifest = validate_manifest(read_json(manifest_path))
    elif raw_manifest is not None:
        raise ValueError("manifest phải là đường dẫn file hợp lệ")

    raw_input = request.get("input")
    if isinstance(raw_input, str) and raw_input.strip():
        image_path = Path(raw_input).expanduser().resolve()
    elif manifest is not None and manifest_path is not None:
        orig = manifest_path.parent / "original.png"
        if orig.is_file():
            image_path = orig
        elif isinstance(manifest.get("input"), str) and manifest["input"].strip():
            image_path = Path(manifest["input"]).expanduser().resolve()
        else:
            raise ValueError("Thiếu đường dẫn ảnh input")
    else:
        raise ValueError("Cần đường dẫn ảnh input hoặc manifest")

    if not image_path.is_file():
        raise ValueError(f"Không tìm thấy ảnh đầu vào: {image_path}")

    bubble_boxes = request.get("bubble_boxes")
    if bubble_boxes is None:
        if manifest is not None:
            bubble_boxes = [
                r["box"] for r in manifest.get("regions", [])
                if isinstance(r, dict) and isinstance(r.get("box"), list) and len(r["box"]) == 4
            ]
        else:
            bubble_boxes = ()
    elif not isinstance(bubble_boxes, (list, tuple)):
        raise ValueError("bubble_boxes phải là danh sách tọa độ")
    return image_path, manifest_path, manifest, bubble_boxes


def _norm_font_key(name):
    text = re.sub(r'[^a-z0-9]', '', str(name or '').lower())
    return re.sub(r'(?:mt|psmt|ps|regular|bold|italic)$', '', text) or text


def desktop_environment(fonts=None):
    """Fast local readiness report for the desktop exporter (Python, models, Photoshop, fonts)."""
    from .engines import list_engines
    info = doctor()
    eng = list_engines()
    missing = []
    warnings = []
    if not info.get('venv'):
        missing.append('Python không chạy trong .venv của MMT')
    bad_pkgs = [k for k, ok in (info.get('packages') or {}).items() if not ok]
    if bad_pkgs:
        missing.append('Thiếu thư viện Python: ' + ', '.join(bad_pkgs))
    if not info.get('tesseract'):
        missing.append('Chưa tìm thấy Tesseract OCR')
    elif info.get('missing_languages'):
        warnings.append('Tesseract thiếu gói ngôn ngữ: ' + ', '.join(info['missing_languages']))
    engines = eng.get('engines') or []
    ready_engines = [e for e in engines if e.get('ready')]
    for e in engines:
        if e.get('missing_models'):
            warnings.append(f"Engine {e['id']} thiếu weights: " + ', '.join(e['missing_models']))
    photoshop_apps = []
    if sys.platform == 'darwin':
        from .desktop_export import _photoshop_sort_key
        cands = list(Path('/Applications').glob('Adobe Photoshop*/Adobe Photoshop*.app'))
        cands += [p for p in Path('/Applications').glob('Adobe Photoshop*.app') if p not in cands]
        photoshop_apps = [str(p) for p in sorted(cands, key=_photoshop_sort_key, reverse=True)]
        if not photoshop_apps:
            missing.append('Chưa tìm thấy Adobe Photoshop trong /Applications')
    else:
        missing.append('Cầu nối xuất Photoshop hiện chỉ hỗ trợ macOS')
    missing_fonts = []
    wanted = [str(f).strip() for f in (fonts or ()) if isinstance(f, str) and f.strip()]
    if wanted:
        font_dirs = [Path('/System/Library/Fonts'), Path('/Library/Fonts'), Path.home() / 'Library' / 'Fonts',
                     Path('/usr/share/fonts'), Path.home() / '.local' / 'share' / 'fonts']
        stems = set()
        for fdir in font_dirs:
            if not fdir.is_dir():
                continue
            try:
                for item in fdir.rglob('*'):
                    if item.suffix.lower() in ('.ttf', '.otf', '.ttc', '.dfont'):
                        stems.add(_norm_font_key(item.stem))
            except OSError:
                continue
        if stems:
            for name in dict.fromkeys(wanted):
                if _norm_font_key(name) not in stems:
                    missing_fonts.append(name)
            if missing_fonts:
                warnings.append('Chưa thấy file font khớp tên (hãy kiểm tra trong Font Book/Photoshop): ' + ', '.join(missing_fonts))
    return {
        'ready': not missing,
        'missing': missing,
        'warnings': warnings,
        'engines_ready': len(ready_engines),
        'engines_total': len(engines),
        'photoshop_apps': photoshop_apps,
        'missing_fonts': missing_fonts,
        'doctor': info,
    }


def natural_key(path):
    return [int(s) if s.isdigit() else s.casefold() for s in re.split(r"(\d+)", path.name)]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Manga Typesetter AI — Windows / macOS / Linux local worker")
    parser.add_argument("--request", type=Path)
    parser.add_argument("--response", type=Path)
    parser.add_argument("--accel", choices=("auto", "cpu", "coreml", "cuda", "mps"), default=None,
                        help="Chế độ tăng tốc phần cứng: auto, cpu, coreml, cuda hoặc mps")
    sub = parser.add_subparsers(dest="command")
    from .model_registry import PROFILES
    from .ui_capabilities import ENTRYPOINT_DEFAULTS, WORKFLOW_PRESETS
    sub.add_parser("presets", help="Hiển thị các workflow preset (fast/balanced/quality)")
    health = sub.add_parser("doctor")
    health.add_argument('--profile', choices=PROFILES)
    health.add_argument('--verify-models', action='store_true')
    dl = sub.add_parser("download-models", help="Tải hoặc kiểm tra weights model theo profile")
    dl.add_argument("--profile", choices=PROFILES, default="auto")
    dl.add_argument("--check-only", action="store_true", help="Chỉ kiểm tra offline mà không tải")
    clean = sub.add_parser("clean", help="Tạo overlay từ mapping đã duyệt trong manifest")
    clean.add_argument("manifest", type=Path)
    translate = sub.add_parser("translate", help="Dịch cả tập: tự thử lại, tiếp tục từ chỗ dừng, không giới hạn thời gian")
    translate.add_argument("--project", type=Path, required=True)
    translate.add_argument("--preset", choices=tuple(WORKFLOW_PRESETS), default=None,
                           help="Áp dụng preset dịch (fast/balanced/quality) vào profile trước khi chạy")
    translate.add_argument("--max-attempts", type=int, default=3)
    translate.add_argument("--no-exclude", action="store_true", help="Không tự loại banner, tựa, bản quyền, chữ ngoài bubble")
    translate.add_argument("--estimate-only", action="store_true",
                           help="Chỉ ước tính trong bộ nhớ (không ghi thay đổi vào file project)")
    translate.add_argument("--retry-parked", action="store_true",
                           help="Thử lại các nhóm đã từng bị parked sau lỗi tạm thời")
    translate.add_argument("--fail-on-memory-unavailable", action="store_true",
                           help="Báo lỗi nhóm thay vì fallback im lặng khi Series Memory không khả dụng")
    translate.add_argument("--no-shorten", action="store_true", help="Không tự rút gọn các dòng làm chữ bị bé")
    translate.add_argument("--no-cast", action="store_true", help="Không tự phân tích nhân vật và xưng hô trước khi dịch")
    scan = sub.add_parser("scan", help="Tiền xử lý độc lập; JSX nhập manifest.json")
    scan.add_argument("input", type=Path)
    scan.add_argument("--out", type=Path, required=True)
    scan.add_argument("--lang", default=None,
                      help="Ngôn ngữ OCR (mặc định jpn_vert khi dùng --preset; eng khi chạy không preset)")
    scan.add_argument("--order", choices=("rtl", "ltr"), default="rtl")
    scan.add_argument("--psm", type=int, default=None,
                      help="Tesseract PSM (mặc định 5 cho jpn_vert, 11 cho ngôn ngữ khác)")
    scan.add_argument('--preset', choices=tuple(WORKFLOW_PRESETS), default=None,
                      help="Áp dụng preset quét (fast/balanced/quality)")
    scan.add_argument('--detector', choices=('opencv', 'ai'), default=None)
    scan.add_argument('--layout', choices=('opencv', 'koharu', 'magi'), default=None)
    scan.add_argument('--detail', choices=('standard', 'multiscale', 'koharu', 'koharu_highres'), default=None)
    scan.add_argument("--translations", type=Path)
    scan.add_argument("--min-conf", type=float, help=argparse.SUPPRESS)  # legacy CLI compatibility
    daemon_cmd = sub.add_parser("daemon", help="Worker nền tiết kiệm RAM trên 127.0.0.1")
    daemon_cmd.add_argument("--state", type=Path, required=True)
    daemon_cmd.add_argument("--idle-timeout", type=float, default=120.0)
    args = parser.parse_args(argv)
    if args.accel:
        os.environ["MANGA_ACCEL"] = args.accel
    if args.command == "presets":
        import json
        print(json.dumps({'presets': WORKFLOW_PRESETS, 'default': 'balanced',
                          'entrypoint_defaults': ENTRYPOINT_DEFAULTS}, ensure_ascii=False, indent=2))
        return 0
    if args.command == "daemon":
        from .project_lock import project_lock
        from .worker_daemon import serve_daemon
        try:
            with project_lock(args.state.with_suffix('.owner'), timeout=0):
                return serve_daemon(args.state, idle_timeout=args.idle_timeout)
        except TimeoutError:
            return 0  # A worker for this state file is already starting or serving.
    if args.request:
        if not args.response:
            parser.error("--response bắt buộc với --request")
        from .worker_heartbeat import heartbeat
        from .translation.providers import collect_request_keys, redact_diagnostic
        import time
        started = time.monotonic()
        def worker_log(message):
            if os.name == 'nt':
                try:
                    with (args.request.parent/'worker.log').open('a',encoding='utf-8') as log:
                        log.write(message+'\n')
                except OSError:
                    pass
            else:
                print(message, flush=True)
        with heartbeat(args.request.parent/'heartbeat'):
            request = None
            try:
                request = read_json(args.request)
                operation = str(request.get('operation', 'unknown'))[:80]
                worker_log('Worker bắt đầu: '+operation)
                result = dispatch(request)
                response = {"ok": True, "result": result}
                code = 0
            except Exception as exc:
                keys = collect_request_keys(request)
                diagnostic = redact_diagnostic(traceback.format_exc(), keys)
                print(diagnostic, end='', file=sys.stderr)
                if os.name=='nt':
                    try:
                        with (args.request.parent/'worker.log').open('a',encoding='utf-8') as log:
                            log.write(diagnostic)
                    except OSError:
                        pass
                response = {"ok": False, "error": redact_diagnostic(exc, keys), "type": type(exc).__name__}
                code = 1
            worker_log('Worker kết thúc: '+str(code)+'; thời gian '+str(round(time.monotonic()-started,1))+' giây')
        if args.request.parent.is_dir():
            write_json(args.response, response, fsync=False, compact=True)
        return code
    if args.command == "translate":
        import json
        from .project_lock import project_lock
        from .translation import autopilot
        def show(info):
            print(json.dumps({'group': f"{info['index']}/{info['total']}", 'status': info['status'], 'attempts': info['attempts'],
                              'error': info['error']}, ensure_ascii=False), flush=True)
        # Automatic cast lookahead is disabled until facts can be retrieved
        # with a verified temporal boundary; --no-cast remains accepted.
        if args.estimate_only:
            # Read-only: never touch or lock the project file, and simulate --preset in memory.
            est = autopilot.estimate(args.project, preset=args.preset)
            if args.preset:
                print(f"[MMT] Ước tính tạm trong bộ nhớ cho preset={args.preset} (chưa lưu vào project).", file=sys.stderr, flush=True)
            print(json.dumps(est, ensure_ascii=False, indent=2))
            return 0
        with project_lock(args.project):
            from .translation import service
            if args.preset:
                from .ui_capabilities import apply_preset_to_profile
                state = service.load(args.project)
                base = state['profiles'][-1]['values'] if state.get('profiles') else None
                service.save_profile(args.project, apply_preset_to_profile(args.preset, None, base_profile=base))
            cur_state = service.load(args.project)
            prof_vals = cur_state['profiles'][-1]['values'] if cur_state.get('profiles') else {}
            mem_vals = prof_vals.get('series_memory') if isinstance(prof_vals.get('series_memory'), dict) else {}
            effective_cfg = {
                'preset': args.preset or 'none',
                'model': prof_vals.get('model'),
                'vision_mode': prof_vals.get('vision_mode', 'off'),
                'dialogue_review': bool(prof_vals.get('dialogue_review', False)),
                'group_size': prof_vals.get('group_size'),
                'context_segments': prof_vals.get('context_segments'),
                'max_input_chars': prof_vals.get('max_input_chars'),
                'temperature': prof_vals.get('temperature'),
                'story_mode': mem_vals.get('story_mode', 'off'),
                'context_qa': bool(mem_vals.get('context_qa', False)),
                'retry_parked': bool(args.retry_parked),
            }
            print('[MMT] Cấu hình dịch thực tế: ' + ' | '.join(f'{k}={v}' for k, v in effective_cfg.items()),
                  file=sys.stderr, flush=True)
            report = autopilot.autopilot(args.project, max_attempts=args.max_attempts,
                                         auto_exclude=not args.no_exclude,
                                         retry_parked=args.retry_parked,
                                         fail_on_memory_unavailable=args.fail_on_memory_unavailable,
                                         progress=show)
            report['effective_config'] = effective_cfg
            if report['all_completed'] and not args.no_shorten:
                from .translation import shorten
                report['shorten'] = shorten.auto_shorten(args.project, report['run_id'])
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report['all_completed']:
            return 0
        if report['done'] and report['parked']:
            ids = ', '.join(item['group_id'] for item in report['parked'][:10])
            print(f"[MMT] Chạy hết hàng đợi nhưng CHƯA ĐỦ ({report['completed']}/{report['total']} nhóm). "
                  f"Còn {len(report['parked'])} nhóm lỗi (parked): {ids}. Chạy lại với --retry-parked.",
                  file=sys.stderr, flush=True)
            return 4
        return 3
    if args.command == "doctor":
        import json
        report = doctor()
        if args.profile:
            from .model_registry import models, status
            rows = models(args.profile)
            report['models'] = {item['path']: status(item, verify=args.verify_models) for item in rows}
            modules = ['numpy', 'cv2', 'PIL', 'pytesseract', 'onnxruntime']
            if args.profile in ('1107', 'assist', 'all'):
                modules += ['torch', 'torchvision', 'transformers', 'safetensors', 'timm', 'einops', 'scipy', 'shapely', 'matplotlib', 'accelerate']
            if args.profile in ('preview', 'aot', 'all'):
                modules += ['torch', 'safetensors']
            if args.profile in ('assist', 'all'):
                modules += ['tokenizers']
            imports = {}
            for module in dict.fromkeys(modules):
                try:
                    probe = subprocess.run([sys.executable, '-c', 'import '+module], capture_output=True, text=True, timeout=90)
                    imports[module] = 'ok' if probe.returncode == 0 else probe.stderr.strip()[-1500:]
                except (OSError, subprocess.TimeoutExpired) as exc:
                    imports[module] = str(exc)
            report['imports'] = imports
            report['ready'] = (report['ready'] and sys.version_info[:2] == (3, 12)
                               and all(value == 'ok' for value in report['models'].values())
                               and all(value == 'ok' for value in imports.values()))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ready"] else 2
    if args.command == "download-models":
        import sys as _sys
        _sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from scripts.download_models import main as dl_main
        dl_argv = ["--profile", args.profile]
        if not args.check_only:
            dl_argv.append("--download")
        return dl_main(dl_argv)
    if args.command == "clean":
        from .engine import render_clean
        manifest = read_json(args.manifest)
        result = render_clean(args.manifest, manifest.get("mapping", []))
        print(result["overlay"])
        print("Clean:", result["applied"], "Thủ công:", result["skipped"])
        return 0
    if args.command == "scan":
        from .engine import analyse, render_clean
        from .ui_capabilities import workflow_preset
        preset_cfg = workflow_preset(args.preset) if args.preset else {}
        if not args.accel and preset_cfg.get('accel'):
            os.environ["MANGA_ACCEL"] = preset_cfg['accel']
        lang = args.lang or preset_cfg.get('lang', 'eng')
        if args.psm is not None:
            psm = args.psm
        elif args.lang is None and 'psm' in preset_cfg:
            psm = int(preset_cfg['psm'])
        else:
            psm = 5 if lang == 'jpn_vert' else 11
        detector = args.detector or preset_cfg.get('detector', 'opencv')
        layout = args.layout or preset_cfg.get('layout', 'opencv')
        detail = args.detail or preset_cfg.get('detail', 'standard')
        accel = os.environ.get('MANGA_ACCEL', 'auto')
        engine_hint = preset_cfg.get('engine', 'baseline')
        if not args.input.exists():
            parser.error("Đầu vào không tồn tại")
        print(f"[MMT] Cấu hình quét thực tế: preset={args.preset or 'none'} | lang={lang} | psm={psm} | "
              f"order={args.order} | detector={detector} | layout={layout} | detail={detail} | "
              f"accel={accel} | clean_engine={engine_hint}", flush=True)
        if not args.preset and (args.lang is None or args.detector is None):
            print("[MMT] Lưu ý: chưa chọn --preset nên đang chạy mặc định nhẹ (opencv/standard/eng). "
                  "Với manga Nhật, thêm --preset balanced (hoặc --lang jpn_vert --psm 5).",
                  file=sys.stderr, flush=True)
        supported = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}
        sources = sorted((p for p in args.input.iterdir() if p.suffix.lower() in supported and not re.search(r'_(clean|typeset)(?:_\d+)?\.[^.]+$',p.name,re.I)), key=natural_key) if args.input.is_dir() else [args.input]
        if not sources:
            parser.error("Không tìm thấy ảnh; PSD cần xuất ảnh tổng hợp từ JSX")
        run = args.out.resolve() / ("run_" + uuid.uuid4().hex[:12])
        run.mkdir(parents=True)
        translations = (import_translation_folder(args.translations) if args.translations.is_dir()
                        else parse_translations(import_text(args.translations))) if args.translations else None
        if translations and len(sources) > 1 and not translations["marked"]:
            parser.error("Nhiều trang cần marker [PAGE 1], [PAGE 2] để tránh ghép lệch")
        results = []
        for index, source in enumerate(sources, 1):
            try:
                target = run / f"{index:03d}_{source.stem}"
                result = analyse(source, target, lang, args.order == "rtl", psm,
                                 detector=detector, layout=layout, detail=detail)
                if translations:
                    number = re.search(r'(\d+)$', source.stem)
                    key = str(int(number[1])) if number and (translations.get('filename_pages') or str(int(number[1])) in translations['pages']) else str(index)
                    lines = translations["pages"].get(key, [])
                    mapping = [{"id": region["id"], "translation": line, "clean": True}
                               for region, line in zip(result["regions"], lines)]
                    if len(lines) != len(result["regions"]):
                        write_json(target / "translation_review.json", {"translations": lines, "mapping": mapping,
                                   "warning": "Số dòng khác số vùng: sửa mapping trong JSX trước khi clean"})
                    else:
                        render_clean(target / "manifest.json", mapping)
                results.append({"page": index, "source": str(source), "ok": True, "manifest": result["manifest"]})
                print(f"[{index}/{len(sources)}] {source.name}: {len(result['regions'])} vùng", flush=True)
            except Exception as exc:
                results.append({"page": index, "source": str(source), "ok": False, "error": str(exc)})
                print(f"LỖI {source.name}: {exc}", file=sys.stderr, flush=True)
            write_json(run / "batch.json", results)
        print("Kết quả:", run)
        return 1 if any(not item["ok"] for item in results) else 0
    parser.print_help()
    return 2
