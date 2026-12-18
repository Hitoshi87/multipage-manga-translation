"""Conservative second opinion for text in learned white speech balloons.

Requires agreement of balloon, text-box and text-pixel models, excludes heads,
and checks the proposed mask against the same source pixels when rendering.
"""
import hashlib
import os
from collections import OrderedDict

import cv2
import numpy as np
from .text_recovery import outline_interior


_PAGE_EVIDENCE = OrderedDict()
_REFINED_CACHE = OrderedDict()


def clear_caches():
    _PAGE_EVIDENCE.clear()
    _REFINED_CACHE.clear()


def page_evidence(rgb, *, remember=False):
    """Reuse model evidence from the same scan pixels (keyed by accelerator policy + pixel hash)."""
    from .comic_text_ai import detect as detect_text
    from .head_protection import detect as detect_heads
    from .model_preview import ctd_mask

    accel = os.environ.get('MANGA_ACCEL', 'auto').lower()
    key = (accel, rgb.shape, hashlib.blake2b(np.ascontiguousarray(rgb), digest_size=16).digest())
    if key in _PAGE_EVIDENCE:
        _PAGE_EVIDENCE.move_to_end(key)
        return _PAGE_EVIDENCE[key]
    evidence = (ctd_mask(rgb), detect_text(rgb), detect_heads(rgb))
    if remember:
        _PAGE_EVIDENCE[key] = evidence
        if len(_PAGE_EVIDENCE) > 6:
            _PAGE_EVIDENCE.popitem(last=False)
    return evidence


def supported_mask(rgb, region, text_mask, detections, heads):
    if region.get('detector')!='ai_balloon' or region.get('detector_confidence',0)<.9:
        return None
    x,y,w,h=region['box']
    # Large balloons can be legitimate. This path still requires independent
    # text-box/pixel agreement, an eroded outline, flat background and head
    # exclusion; keep a hard cap for page-sized false detections.
    if w*h>rgb.shape[0]*rgb.shape[1]*.20:return None
    polygon=outline_interior(region)
    if polygon is None:return None
    support=np.zeros((h,w),np.uint8)
    for d in detections:
        if d['kind']!='in_bubble' or d['confidence']<.9:continue
        tx,ty,tw,th=d['box']
        overlap=max(0,min(x+w,tx+tw)-max(x,tx))*max(0,min(y+h,ty+th)-max(y,ty))
        if overlap/(tw*th)<.85:continue
        support[max(0,ty-y-3):min(h,ty+th-y+3),max(0,tx-x-3):min(w,tx+tw-x+3)]=1
    from .clean_refinement import complete_glyphs, enclosed_text_support
    rc_key = (id(rgb), id(text_mask), len(detections), bool(heads), rgb.shape, text_mask.shape)
    cached_rc = _REFINED_CACHE.get(rc_key)
    if cached_rc is not None and cached_rc[0] is rgb and cached_rc[1] is text_mask and cached_rc[2] is detections:
        _REFINED_CACHE.move_to_end(rc_key)
        refined, enclosed_full = cached_rc[3], cached_rc[4]
    else:
        refined = complete_glyphs(rgb, text_mask, detections)
        enclosed_full = enclosed_text_support(rgb, detections) if heads else None
        _REFINED_CACHE[rc_key] = (rgb, text_mask, detections, refined, enclosed_full)
        if len(_REFINED_CACHE) > 4:
            _REFINED_CACHE.popitem(last=False)
    target=(refined[y:y+h,x:x+w]>0)&(support>0)
    if target.sum()<8:return None
    allowed=cv2.erode(polygon,np.ones((3,3),np.uint8))>0
    enclosed=enclosed_full[y:y+h,x:x+w] if enclosed_full is not None else np.zeros((h,w),np.uint8)
    for hx,hy,hw,hh in heads:
        left=max(0,hx-x);right=min(w,hx+hw-x);top=max(0,hy-y);bottom=min(h,hy+hh-y)
        if right>left and bottom>top:allowed[top:bottom,left:right]&=enclosed[top:bottom,left:right]>0
    if np.count_nonzero(target&allowed)/target.sum()<.98:return None
    mask=cv2.dilate(target.astype(np.uint8),np.ones((3,3),np.uint8))*(allowed.astype(np.uint8))
    gray=cv2.cvtColor(rgb[y:y+h,x:x+w],cv2.COLOR_RGB2GRAY)
    # Drawing/texture around the proposed text is not a flat balloon background.
    ring=(cv2.dilate(mask,np.ones((7,7),np.uint8))>0)&(mask==0)&allowed
    if ring.sum()<10 or np.mean(gray[ring]>=220)<.9:return None
    if mask.sum()/max(1,np.count_nonzero(allowed))>.24:return None
    return mask*255
