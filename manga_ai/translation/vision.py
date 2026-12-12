"""Bounded, provenance-checked visual context for one translation group."""
import base64
import io
import math
from pathlib import Path
from ..runtime.resources import sha256_file

MAX_PAGES = 4
MAX_DIMENSION = 1800
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_ALPHA_PNG_BYTES = 600 * 1024
MAX_DETAIL_CROPS = 8


def image_plan(state, group, mode):
    if mode == 'off':return []
    if mode not in ('target_crop','page'):raise ValueError('Chế độ ảnh không hợp lệ')
    pages={p['page_id']:p for p in state['pages']}
    segments={s['id']:s for p in state['pages'] for s in p['segments']}
    per_page={}
    for target in group['targets']:
        s=segments.get(target['id'])
        if not s:raise ValueError('Không tìm thấy segment ảnh')
        per_page.setdefault(s['page_id'],[]).append(s)
    if len(per_page)>MAX_PAGES:raise ValueError('Một nhóm vision tối đa bốn trang; giảm kích thước nhóm')
    plan=[]
    for page_id,items in per_page.items():
        page=pages[page_id];image=Path(page['manifest']).parent/'original.png'
        if not image.is_file() or not page.get('image_digest') or sha256_file(image)!=page['image_digest']:
            raise ValueError('Ảnh nguồn đã thay đổi; cần index lại')
        from PIL import Image
        with Image.open(image) as im:width,height=im.size
        if mode=='page':box=[0,0,width,height]
        else:
            x1=min(s['box'][0] for s in items);y1=min(s['box'][1] for s in items)
            x2=max(s['box'][0]+s['box'][2] for s in items);y2=max(s['box'][1]+s['box'][3] for s in items)
            pad=max(24,round(max(x2-x1,y2-y1)*.10))
            box=[max(0,x1-pad),max(0,y1-pad),min(width,x2+pad),min(height,y2+pad)]
        def relative(segment):
            x, y, w, h = segment['box']
            return [x-box[0], y-box[1], x+w-box[0], y+h-box[1]]

        plan.append({'page_id':page_id,'target_ids':[s['id'] for s in items],'crop_xyxy':box,
                     'targets_boxes':[relative(s) for s in items],
                     'protected_boxes':[relative(s) for s in page['segments']],
                     'target_labels':'numbered_outlines',
                     'image_sha256':page['image_digest'],'image_path':str(image),'mode':mode})
    return plan


def public_plan(plan):
    return [{k:v for k,v in item.items() if k not in {'image_path','targets_boxes','protected_boxes'}} for item in plan]


def focused_plan(state, targets):
    """One enlarged, separately mapped image per target; bounded per request."""
    if not 1 <= len(targets) <= MAX_DETAIL_CROPS:
        raise ValueError('Cần 1–8 vùng ảnh cận')
    result=[]
    for index,target in enumerate(targets):
        item=image_plan(state,{'targets':[target]},'target_crop')[0]
        item['mode']='detail_sheet'
        item.pop('target_labels')
        item['cells']=[{'label':str(index+1),'target_id':target['id'],'crop_xyxy':item['crop_xyxy']}]
        result.append(item)
    return result


def _numbered_outlines(crop, item):
    from PIL import Image, ImageDraw, ImageFont

    width, height = crop.size
    margin = 24
    crop.thumbnail((MAX_DIMENSION-2*margin, MAX_DIMENSION-2*margin), Image.Resampling.LANCZOS)
    canvas = Image.new(crop.mode, (crop.width+2*margin, crop.height+2*margin), 'white')
    canvas.paste(crop, (margin, margin))
    ink = '#145d9c'
    marks = Image.new('RGBA', canvas.size)
    draw = ImageDraw.Draw(marks)
    occupied = Image.new('1', canvas.size)
    occupancy = ImageDraw.Draw(occupied)
    try:
        font = ImageFont.load_default(size=13)
    except TypeError:
        font = ImageFont.load_default()

    def scaled(box):
        x0, y0, x1, y1 = box
        return (margin + math.floor(x0*crop.width/width), margin + math.floor(y0*crop.height/height),
                margin + math.ceil(x1*crop.width/width)-1, margin + math.ceil(y1*crop.height/height)-1)

    protected = [scaled(b) for b in item['protected_boxes']]
    boxes = [scaled(b) for b in item['targets_boxes']]
    for x0, y0, x1, y1 in boxes:
        draw.rectangle((x0-2, y0-2, x1+2, y1+2), outline=ink)
    for box in protected:
        draw.rectangle(box, fill=(0, 0, 0, 0))
        occupancy.rectangle(box, fill=1)
    overflow = []
    for number, (x0, y0, x1, y1) in enumerate(boxes, 1):
        label = str(number)
        a, b, c, d = font.getbbox(label)
        w, h = c-a+8, d-b+6
        candidates = [(x0, y0-h-2), (x1-w+1, y0-h-2), (x1+2, y0), (x0-w-2, y0),
                      (x0, y1+2), (x1-w+1, y1+2)]
        for x, y in candidates:
            if x < 0 or y < 0 or x+w > canvas.width or y+h > canvas.height:
                continue
            if occupied.crop((x, y, x+w, y+h)).getbbox():
                continue
            draw.rectangle((x, y, x+w-1, y+h-1), fill=ink)
            draw.text((x+4-a, y+3-b), label, font=font, fill='white')
            occupancy.rectangle((x, y, x+w-1, y+h-1), fill=1)
            break
        else:
            overflow.append(f'{label} ({max(0, x0-margin)}, {max(0, y0-margin)})')
    canvas.paste(marks, mask=marks.getchannel('A'))
    if overflow:
        # Dense/overlapping boxes may have no space for an adjacent badge.
        # Put remaining labels in a margin with their image-relative corner.
        columns = max(8, canvas.width//110)
        footer = Image.new(canvas.mode, (max(canvas.width, columns*110),
                                   canvas.height+18*math.ceil(len(overflow)/columns)), 'white')
        footer.paste(canvas)
        draw = ImageDraw.Draw(footer)
        for i, label in enumerate(overflow):
            draw.text((8+(i%columns)*110, canvas.height+(i//columns)*18), label, font=font, fill=ink)
        canvas = footer
    return canvas


def image_parts(plan):
    from PIL import Image, ImageDraw, ImageFont
    parts=[]
    for item in plan:
        if sha256_file(item['image_path'])!=item['image_sha256']:raise ValueError('Ảnh nguồn đã thay đổi')
        with Image.open(item['image_path']) as image:
            if item['mode']=='detail_sheet':
                cells=item['cells'];cell_w,cell_h=600,400;columns=1 if len(cells)==1 else 2
                crop=Image.new('RGB',(cell_w*columns,cell_h*((len(cells)+columns-1)//columns)),'white')
                draw=ImageDraw.Draw(crop)
                try:font=ImageFont.load_default(size=26)
                except TypeError:font=ImageFont.load_default()
                for index,cell in enumerate(cells):
                    x=(index%columns)*cell_w;y=(index//columns)*cell_h
                    detail=image.crop(tuple(cell['crop_xyxy'])).convert('RGBA')
                    detail.thumbnail((cell_w-20,cell_h-45),Image.Resampling.LANCZOS)
                    # Enlarge small text for visual inspection; this does not
                    # add source detail and is never treated as verified OCR.
                    scale=min((cell_w-20)/detail.width,(cell_h-45)/detail.height,3)
                    if scale>1:detail=detail.resize((max(1,round(detail.width*scale)),max(1,round(detail.height*scale))),Image.Resampling.LANCZOS)
                    crop.paste(detail,(x+(cell_w-detail.width)//2,y+35),detail.getchannel('A'))
                    draw.text((x+10,y+4),cell['label'],font=font,fill='black')
            else:
                crop=image.crop(tuple(item['crop_xyxy']))
                has_alpha = 'A' in crop.getbands() or 'transparency' in crop.info
                crop = crop.convert('RGBA' if has_alpha else 'RGB')
                if has_alpha and crop.getchannel('A').getextrema() == (255, 255):
                    crop = crop.convert('RGB')
                if item.get('targets_boxes'):
                    crop=_numbered_outlines(crop,item)
            crop.thumbnail((MAX_DIMENSION,MAX_DIMENSION),Image.Resampling.LANCZOS)
        with io.BytesIO() as stream:
            mime = 'image/jpeg'
            if crop.mode == 'RGBA':
                crop.save(stream, format='PNG', optimize=True)
                if stream.tell() <= MAX_ALPHA_PNG_BYTES:
                    mime = 'image/png'
                else:
                    stream.seek(0)
                    stream.truncate()
                    background = Image.new('RGB', crop.size, 'white')
                    background.paste(crop, mask=crop.getchannel('A'))
                    crop = background
            if mime == 'image/jpeg':
                crop.save(stream, format='JPEG', quality=88, optimize=True, subsampling=0)
            if stream.tell() > MAX_IMAGE_BYTES:
                raise ValueError('Ảnh crop quá lớn cho request')
            with stream.getbuffer() as data:
                encoded = base64.b64encode(data).decode('ascii')
        parts.append({'type':'image_url','image_url':{'url':f'data:{mime};base64,{encoded}'}})
    return parts


def role_preview(path, source, people, segments):
    """Editor-only overlay. Never substitute this file for original.png."""
    from PIL import Image, ImageDraw
    with Image.open(source) as im:
        w, h = im.size
        im.thumbnail((430, 590))
        canvas = im.convert('RGB')
    draw = ImageDraw.Draw(canvas)
    def mark(b, label, color):
        x, y, x1, y1 = [round(v * s) for v, s in zip(b, [canvas.width/w, canvas.height/h]*2)]
        draw.rectangle((x, y, x1, y1), outline=color)
        draw.rectangle((x, y, x+7*len(label)+3, y+12), fill=color)
        draw.text((x+1, y), label, fill='white')
    for i, rect in enumerate(people, 1):
        mark(rect, str(i), '#05674e')
    for row in segments:
        x, y, width, height = row['box']
        mark((x, y, x+width, y+height), row['region_id'], '#933253')
    canvas.save(path, format='PNG')
