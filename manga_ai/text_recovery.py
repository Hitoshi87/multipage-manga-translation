"""Bounded Japanese OCR retries and conservative punctuation evidence.

Punctuation is inferred from repeated glyph geometry inside a strong AI balloon,
never from a fabricated OCR confidence. All cleaning masks remain pixel-local.
"""
import re
import cv2
import numpy as np


def outline_interior(region):
    x,y,w,h=region['box']
    points=np.asarray(region.get('outline',[]),dtype=np.int32)
    if points.ndim!=2 or points.shape[1]!=2 or len(points)<3:return None
    mask=np.zeros((h,w),np.uint8)
    cv2.fillPoly(mask,[points-np.array([x,y])],255)
    return mask


def quality(words):
    text=''.join(w['text'] for w in words)
    chars=len(re.findall(r'[\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff]',text))
    conf=sum(w['confidence'] for w in words)/len(words) if words else 0
    ratio=chars/max(1,len(text))
    return conf+min(chars,12)*1.2+ratio*15 if chars else -1


def recover_words(rgb, candidate, base, read_words, check):
    text=''.join(w['text'] for w in base)
    chars=len(re.findall(r'[\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff]',text))
    conf=sum(w['confidence'] for w in base)/len(base) if base else 0
    if (chars>=3 and conf>=80) or (chars>=1 and conf>=88):
        return base
    x,y,w,h=candidate['box'];crop=rgb[y:y+h,x:x+w].copy()
    interior=cv2.erode(candidate['interior'],np.ones((3,3),np.uint8))
    crop[interior==0]=255
    gray=cv2.cvtColor(crop,cv2.COLOR_RGB2GRAY)
    yy,xx=np.nonzero((gray<190)&(interior>0))
    if not len(xx):return base
    left=max(0,int(xx.min())-5);top=max(0,int(yy.min())-5)
    right=min(w,int(xx.max())+6);bottom=min(h,int(yy.max())+6)
    tight=crop[top:bottom,left:right]
    scale=min(3.0,1600/max(tight.shape[:2]))
    tight=cv2.resize(tight,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
    gray_tight=cv2.cvtColor(tight,cv2.COLOR_RGB2GRAY)
    _,binary=cv2.threshold(gray_tight,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
    passes=[(tight,'jpn_vert',5,'tight_vertical'),(binary,'jpn_vert',5,'binary_vertical')]
    if chars<3 or right-left>(bottom-top)*.65:
        passes.append((tight,'jpn',6,'tight_horizontal'))
    best=base;best_score=quality(base)
    for image,lang,psm,name in passes:
        check()
        padded=cv2.copyMakeBorder(image,15,15,15,15,cv2.BORDER_CONSTANT,value=255 if image.ndim==2 else (255,255,255))
        try:words=read_words(padded,lang,psm,4)
        except RuntimeError:continue
        for word in words:
            wx,wy,ww,wh=word['box']
            word['box']=[x+left+round((wx-15)/scale),y+top+round((wy-15)/scale),max(1,round(ww/scale)),max(1,round(wh/scale))]
            word['ocr_pass']=name
        score=quality(words)
        if score>best_score+3:best=words;best_score=score
    return best


def punctuation_mask(rgb, interior):
    """Only repeated dots or matched ! stem/dot pairs on a flat white interior."""
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    inner=cv2.erode(interior,np.ones((3,3),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)
    total=cv2.countNonZero(inner)
    if not total:return None
    background=rgb[(inner>0)&(gray>=220)]
    if len(background)<total*.8 or np.min(np.median(background,axis=0))<245 or np.max(np.std(background.astype(float),axis=0))>7:
        return None
    kind=None
    matched_parts=None
    dot_limit=max(6,min(16,round(min(gray.shape)*.11)))
    dark=(gray<220)&(inner>0)
    dark_count=int(np.count_nonzero(dark))
    if dark_count/total>.15:
        return None
    for ink_thresh in (130, 180):
        ink=(gray<ink_thresh)&(inner>0)
        n,labels,stats,_=cv2.connectedComponentsWithStats(ink.astype(np.uint8),8)
        parts=[list(map(int,s)) for s in stats[1:] if s[4]>=2]
        if not 2<=len(parts)<=40:
            continue
        cand=None
        if len(parts)>=3 and all(max(s[2:4])<=dot_limit and .45<=s[2]/s[3]<=2.2 and s[4]/(s[2]*s[3])>=.4 for s in parts):
            for axis in (0,1):
                groups=[];tolerance=max(3,float(np.median([s[axis+2] for s in parts]))*2.5)
                for s in sorted(parts,key=lambda s:s[axis]+s[axis+2]/2):
                    center=s[axis]+s[axis+2]/2
                    if not groups or abs(center-np.mean([v[axis]+v[axis+2]/2 for v in groups[-1]]))>tolerance:groups.append([])
                    groups[-1].append(s)
                if len(groups)>3 or any(len(g)<3 for g in groups):continue
                valid=True;other=1-axis
                for group in groups:
                    centers=sorted(s[other]+s[other+2]/2 for s in group);gaps=np.diff(centers)
                    diameter=max(2.0, float(np.median([s[other+2] for s in group])))
                    if min(gaps)<diameter*1.3 or max(gaps)>diameter*6.5 or np.std(gaps)/np.mean(gaps)>.28:valid=False
                if valid:cand='ellipsis';break
        if cand is None and len(parts) in (2,4):
            dots=[s for s in parts if .5<=s[2]/s[3]<=2.0 and max(s[2:4])<=dot_limit+2]
            dot_ids={id(d) for d in dots}
            uppers=[s for s in parts if id(s) not in dot_ids and s[3]>=10 and s[3]>=s[2]*1.05 and s[3]<=s[2]*12]
            if len(uppers)==len(dots) and len(uppers) in (1,2) and len(uppers)+len(dots)==len(parts):
                matched=set();marks=[]
                for upper in sorted(uppers, key=lambda s: s[0]):
                    is_bang = upper[3] >= upper[2] * 2.8
                    fill_r = upper[4] / max(1, upper[2] * upper[3])
                    if not is_bang and not (1.05 <= upper[3] / max(1, upper[2]) <= 2.8 and .18 <= fill_r <= .78):
                        marks = []
                        break
                    matches=[i for i,d in enumerate(dots) if i not in matched
                             and abs(d[0]+d[2]/2 - (upper[0]+upper[2]/2)) <= max(upper[2],d[2])*(.60 if is_bang else .75)
                             and 0 <= d[1]-upper[1]-upper[3] <= upper[3]*(.45 if is_bang else .55)
                             and (1.8 <= upper[4]/max(1,d[4]) <= 24)]
                    if len(matches)!=1:
                        marks = []
                        break
                    matched.add(matches[0])
                    marks.append('!' if is_bang else '?')
                if len(marks) == len(uppers):
                    cand = ''.join(marks)
        if cand is None:
            continue
        boxes=np.zeros_like(gray)
        for x,y,w,h,_ in parts:
            boxes[max(0,y-2):y+h+2,max(0,x-2):x+w+2]=255
        if np.count_nonzero(dark&(boxes==0))>max(2,dark_count*.03):
            continue
        kind=cand
        matched_parts=boxes
        break
    if kind is None or matched_parts is None:return None
    mask=(dark&(matched_parts>0)).astype(np.uint8)*255
    mask=cv2.bitwise_and(cv2.dilate(mask,np.ones((3,3),np.uint8)),inner)
    return mask,kind
