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
    opened={}
    try:
        for item in plan:
            path_key=item['image_path']
            image=opened.get(path_key)
            if image is None:
                if sha256_file(path_key)!=item['image_sha256']:raise ValueError('Ảnh nguồn đã thay đổi')
                image=Image.open(path_key)
                opened[path_key]=image
            elif item['image_sha256']!=sha256_file(path_key):
                raise ValueError('Ảnh nguồn đã thay đổi')
            if item['mode']=='detail_sheet':
                cells=item['cells']
                try:font=ImageFont.load_default(size=22)
                except TypeError:font=ImageFont.load_default()
                if len(cells)==1:
                    cell=cells[0]
                    cbox=tuple(cell['crop_xyxy'])
                    detail=image.crop(cbox).convert('RGBA')
                    # Preserve native orientation and high legibility (up to 1280px)
                    # instead of crushing tall vertical bubbles into a 600x400 box.
                    max_side=1280
                    orig_w,orig_h=detail.size
                    if max(orig_w,orig_h)>max_side:
                        detail.thumbnail((max_side,max_side),Image.Resampling.LANCZOS)
                    elif max(orig_w,orig_h)<320:
                        up=min(320/max(1,max(orig_w,orig_h)),2.0)
                        if up>1:
                            detail=detail.resize((max(1,round(orig_w*up)),max(1,round(orig_h*up))),Image.Resampling.LANCZOS)
                    sx=detail.width/max(1,orig_w);sy=detail.height/max(1,orig_h)
                    pad_x,pad_top,pad_bot=10,32,10
                    cw=max(detail.width+2*pad_x,120)
                    ch=detail.height+pad_top+pad_bot
                    crop=Image.new('RGB',(cw,ch),'white')
                    ox=(cw-detail.width)//2;oy=pad_top
                    crop.paste(detail,(ox,oy),detail.getchannel('A'))
                    draw=ImageDraw.Draw(crop)
                    tboxes=item.get('targets_boxes') or []
                    if tboxes:
                        tx0,ty0,tx1,ty1=tboxes[0]
                        rx0=max(0,ox+math.floor(tx0*sx)-2);ry0=max(0,oy+math.floor(ty0*sy)-2)
                        rx1=min(cw-1,ox+math.ceil(tx1*sx)+1);ry1=min(ch-1,oy+math.ceil(ty1*sy)+1)
                        draw.rectangle((rx0,ry0,rx1,ry1),outline='#145d9c',width=2)
                    draw.text((10,4),cell['label'],font=font,fill='black')
                else:
                    cell_w,cell_h=600,600;columns=2
                    crop=Image.new('RGB',(cell_w*columns,cell_h*((len(cells)+columns-1)//columns)),'white')
                    draw=ImageDraw.Draw(crop)
                    for index,cell in enumerate(cells):
                        x=(index%columns)*cell_w;y=(index//columns)*cell_h
                        detail=image.crop(tuple(cell['crop_xyxy'])).convert('RGBA')
                        detail.thumbnail((cell_w-20,cell_h-45),Image.Resampling.LANCZOS)
                        scale=min((cell_w-20)/detail.width,(cell_h-45)/detail.height,2)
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
                prefer_png = crop.mode == 'RGBA' or item['mode'] == 'detail_sheet'
                if prefer_png:
                    crop.save(stream, format='PNG', optimize=True)
                    if stream.tell() <= MAX_ALPHA_PNG_BYTES:
                        mime = 'image/png'
                    else:
                        stream.seek(0)
                        stream.truncate()
                        if crop.mode == 'RGBA':
                            background = Image.new('RGB', crop.size, 'white')
                            background.paste(crop, mask=crop.getchannel('A'))
                            crop = background
                if mime == 'image/jpeg':
                    crop.save(stream, format='JPEG', quality=92 if item['mode'] == 'detail_sheet' else 88, optimize=True, subsampling=0)
                if stream.tell() > MAX_IMAGE_BYTES:
                    raise ValueError('Ảnh crop quá lớn cho request')
                with stream.getbuffer() as data:
                    encoded = base64.b64encode(data).decode('ascii')
            parts.append({'type':'image_url','image_url':{'url':f'data:{mime};base64,{encoded}'}})
    finally:
        for image in opened.values():
            try:image.close()
            except Exception:pass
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
