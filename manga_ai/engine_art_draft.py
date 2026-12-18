"""Opt-in reconstruction of text over artwork for editable, reviewable drafts.

The restored pixels are generated, never verified original artwork. The engine
only modifies text-supported regions selected in mapping and clips to the
balloon interior. It does not silently change the default clean engine.
"""
from pathlib import Path
import cv2
import numpy as np
from .engine import check_cancel,clean_overlay,read_image,save_image
from .flat_ink import detect_heads, flat_ink_mask
from .head_protection import protect as head_protect
from .io import checked_mapping,read_json,validate_manifest
from .runtime.resources import read_gray
from .text_recovery import outline_interior
from .tone_screentone import restore_flat, restore_gradient, restore_screentone


def _local_glyph_mask(rgb,region,base,detections):
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY);height,width=gray.shape
    scale=max(1.0, max(height, width) / 1440.0)
    max_area=1600.0 * scale * scale
    max_long=75.0 * scale
    max_short=24.0 * scale
    max_side=160.0 * scale
    x,y,w,h=region['box'];polygon=outline_interior(region)
    if polygon is None or region.get('detector')!='ai_balloon':return None
    interior=cv2.erode(polygon,np.ones((7,7),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)>0
    mask=np.zeros((height,width),np.uint8);matched=0
    for d in detections:
        if d.get('kind')!='in_bubble' or d.get('confidence',0)<.8:continue
        tx,ty,tw,th=d['box'];overlap=max(0,min(x+w,tx+tw)-max(x,tx))*max(0,min(y+h,ty+th)-max(y,ty))
        if overlap/max(1,tw*th)<.85:continue
        matched+=1;pad=round(8*scale);x0=max(0,tx-pad);y0=max(0,ty-pad);x1=min(width,tx+tw+pad);y1=min(height,ty+th+pad)
        local_gray=gray[y0:y1,x0:x1]
        med=float(np.median(local_gray)) if local_gray.size else 255.0
        ink=((local_gray > max(150.0, med + 70.0)) if med < 100.0 else (local_gray < 110)).astype(np.uint8)
        n,labels,stats,_=cv2.connectedComponentsWithStats(ink,8)
        for i in range(1,n):
            xx,yy,ww,hh,area=stats[i]
            # Avoid large artwork components and clipped shapes (scaled by page resolution).
            if area<3 or area>max_area or (ww>max_long and hh>max_short) or (hh>max_long and ww>max_short) or ww>max_side or hh>max_side or xx==0 or yy==0 or xx+ww>=x1-x0 or yy+hh>=y1-y0:continue
            component=labels[yy:yy+hh,xx:xx+ww]==i
            evidence=base[y0+yy:y0+yy+hh,x0+xx:x0+xx+ww]>0
            if np.count_nonzero(component&evidence)/area<.3:continue
            patch=mask[y0+yy:y0+yy+hh,x0+xx:x0+xx+ww];patch[component]=1
    if not matched or np.count_nonzero(mask)<8:return None
    allowed=np.zeros_like(mask);allowed[y:y+h,x:x+w]=interior.astype(np.uint8)
    # Keep complete glyph components whose core sits inside `interior` so glyphs near the
    # outline margin are not sliced in half, while clipping the wide 17x17 context halo to `interior`.
    core=cv2.dilate(mask,np.ones((3,3),np.uint8))
    box_guard=np.zeros_like(mask)
    if w>6 and h>6:
        box_guard[y+3:y+h-3,x+3:x+w-3]=(polygon[3:h-3,3:w-3]>0) | (gray[y+3:y+h-3,x+3:x+w-3]<245)
    core*=box_guard
    halo=cv2.dilate(core,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(17,17)))*allowed
    mask=np.maximum(core if np.count_nonzero(mask&allowed)>=np.count_nonzero(mask)*.5 else mask*allowed,halo)
    # Refuse an almost whole-balloon erasure or a suspiciously tiny mask.
    if np.count_nonzero(mask)<8 or np.count_nonzero(mask)>np.count_nonzero(interior)*.65:return None
    return mask


def render(manifest_path,mapping,cancel=None,preview=False):
    from .model_preview import detailed_mask,lama_clean
    manifest_path=Path(manifest_path).resolve();root=manifest_path.parent
    manifest=validate_manifest(read_json(manifest_path));mapping=checked_mapping(manifest,mapping)
    original=read_image(root/'original.png')
    overlay,result=clean_overlay(original,manifest,mapping,root,cancel)
    skipped=set(result['skipped']);regions={r['id']:r for r in manifest['regions']}
    selected = [m['id'] for m in mapping if m['clean'] and m['id'] in skipped
                and not regions[m['id']].get('highres_conflict')
                and result.get('skip_reason_codes', {}).get(m['id']) != 'HIGHRES_PROTECTED'
                and regions[m['id']].get('detector') == 'ai_balloon'
                and len(regions[m['id']].get('outline') or []) >= 3
                and regions[m['id']].get('clean_method') != 'review_only'
                and regions[m['id']].get('ocr_status') != 'unconfirmed']
    flat_ids = []
    flat_masks = {}
    heads = None
    checked_heads = False
    for rid in selected:
        check_cancel(cancel)
        region = regions[rid]
        if (region.get('clean_method') != 'japanese_bubble_components'
                or not set(region.get('warnings', ())).issubset({
                    'Nền/chi tiết chưa đủ tin cậy', 'OCR có độ tin cậy thấp',
                    'AI chưa đủ tin cậy: cần duyệt vùng', 'Mask chưa phủ hết chữ đã nhận diện'})):
            continue
        x, y, w, h = region['box']
        mask_file = root/'masks'/f'{rid}.png'
        if not mask_file.is_file():
            continue
        seed = read_gray(mask_file)
        if seed is None or seed.shape != (h, w):
            continue
        if not checked_heads:
            heads = detect_heads(original)
            checked_heads = True
        if heads is None:
            break
        proof = flat_ink_mask(original, region, seed, heads)
        if proof is None:
            continue
        active, paper = proof
        if any(active[max(0, oy-y):min(h, oy+oh-y), max(0, ox-x):min(w, ox+ow-x)].any()
               for other in regions.values() if other['id'] != rid
               for ox, oy, ow, oh in [other['box']]
               if ox < x+w and ox+ow > x and oy < y+h and oy+oh > y):
            continue
        patch = overlay[y:y+h, x:x+w]
        patch[active, :3] = paper
        patch[active, 3] = 255
        flat_ids.append(rid)
        flat_masks[rid] = (x, y, active.copy())
    restored_ids = set(flat_ids)
    selected = [rid for rid in selected if rid not in restored_ids]
    risk=[];tone_ids=[];art_mask=np.zeros(original.shape[:2],np.uint8)
    risk_masks={};painted_masks=dict(flat_masks)
    if selected:
        check_cancel(cancel)
        if not checked_heads:
            heads = detect_heads(original)
            checked_heads = True
        if heads is None:
            codes_map = result.setdefault('skip_reason_codes', {})
            for rid in selected:
                result['blocked'][rid] = 'Thiếu hoặc lỗi model bảo vệ đầu/mặt (animeheadsv3.onnx); giữ lại để duyệt'
                codes_map[rid] = 'HEAD_PROTECTION_UNAVAILABLE'
            selected = []
    if selected:
        base,detections=detailed_mask(original,'ctd',cancel,target_boxes=[regions[rid]['box'] for rid in selected])
        for rid in selected:
            check_cancel(cancel);candidate=_local_glyph_mask(original,regions[rid],base,detections)
            if candidate is None:continue
            if heads:
                candidate = head_protect(candidate, heads)
            # Never let one selected region erase pixels of an unselected bubble.
            for other in manifest['regions']:
                if other['id']==rid or other['id'] in selected:continue
                ox,oy,ow,oh=other['box']
                opoly = outline_interior(other)
                if opoly is not None and opoly.shape == (oh, ow):
                    sub = candidate[oy:oy+oh, ox:ox+ow]
                    sub[opoly > 0] = 0
                else:
                    candidate[oy:oy+oh,ox:ox+ow]=0
            if not np.any(candidate):continue
            region = regions[rid]
            x, y, w, h = region['box']
            patch = np.s_[y:y+h, x:x+w]
            # The wide LaMa halo is useful for synthesis. For a background
            # match, use the tighter detector support and validate around it.
            support = cv2.dilate((base[patch] > 0).astype(np.uint8), np.ones((5, 5), np.uint8))
            local_mask = candidate[patch] & support
            interior = outline_interior(region)
            restored = restore_flat(original[patch], local_mask, interior)
            if restored is None:
                restored = restore_gradient(original[patch], local_mask, interior)
            if restored is None:
                restored = restore_screentone(original[patch], local_mask, interior)
            if restored is not None:
                target = overlay[patch]
                active = (local_mask > 0) & (target[:, :, 3] == 0) & np.any(restored != original[patch], axis=2)
                if np.any(active):
                    target[active, :3] = restored[active]
                    target[active, 3] = 255
                    tone_ids.append(rid)
                    painted_masks[rid] = (x, y, active.copy())
            else:
                art_mask=np.maximum(art_mask,candidate);risk.append(rid)
                risk_masks[rid]=(x, y, candidate[patch] > 0)
    if risk:
        if manifest.get('koharu_highres'):
            from .koharu_highres import panel_inpaint
            reconstructed = panel_inpaint(original, art_mask, manifest['koharu_highres'], lama_clean, cancel)
        else:
            reconstructed = lama_clean(original, art_mask, cancel)
        active=(art_mask>0)&(overlay[:,:,3]==0)
        overlay[active,:3]=reconstructed[active];overlay[active,3]=255
        for rid, (x, y, rmask) in risk_masks.items():
            painted_masks[rid] = (x, y, rmask & active[y:y+rmask.shape[0], x:x+rmask.shape[1]])
    wiped_ids = set()
    if manifest.get('koharu_highres'):
        from .koharu_highres import protected_pixels
        overlay[protected_pixels(manifest, {m['id'] for m in mapping if m['clean']})] = 0
        for rid, (x, y, pmask) in painted_masks.items():
            if not np.any(pmask & (overlay[y:y+pmask.shape[0], x:x+pmask.shape[1], 3] > 0)):
                wiped_ids.add(rid)
        if wiped_ids:
            flat_ids = [r for r in flat_ids if r not in wiped_ids]
            tone_ids = [r for r in tone_ids if r not in wiped_ids]
            risk = [r for r in risk if r not in wiped_ids]
            restored_ids -= wiped_ids
    path=root/('trial_art_draft_overlay.png' if preview else 'art_draft_overlay.png');save_image(path,overlay)
    restored_ids.update(tone_ids + risk)
    blocked = {k:v for k,v in result['blocked'].items() if k not in restored_ids}
    codes = {k:v for k,v in result.get('skip_reason_codes',{}).items() if k not in restored_ids}
    for rid in wiped_ids:
        blocked[rid] = 'HighRes giữ lại chữ hoặc SFX chưa duyệt'
        codes[rid] = 'HIGHRES_PROTECTED'
    return {'overlay':str(path),'applied':result['applied']+flat_ids+tone_ids+risk,'skipped':[x for x in result['skipped'] if x not in restored_ids],
            'blocked':blocked,
            'skip_reason_codes':codes,
            'art_inpaint_ids':risk,'tone_restore_ids':tone_ids,'review_required':True,'manifest':str(manifest_path)}
