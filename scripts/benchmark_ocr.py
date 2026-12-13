"""Compare OCR engines on reviewed page/region references, without altering manifests.

Input JSON: {"pages":[{"manifest":"/path/manifest.json","references":{"B001":"..."}}]}.
References may contain manga text and should be stored outside the public source tree.
"""
import argparse
import json
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from manga_ai.io import read_json, validate_manifest, write_json


def normalize(text):
    return ''.join(unicodedata.normalize('NFKC', text).split())


def edit_distance(a,b):
    previous=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        current=[i]+[0]*len(b)
        for j,y in enumerate(b,1):
            current[j]=min(current[j-1]+1,previous[j]+1,previous[j-1]+(x!=y))
        previous=current
    return previous[-1]


def text_metrics(rows, engine):
    """Count character edits separately from punctuation and layout differences."""
    def letters(s):
        return ''.join(c for c in normalize(s) if c.isalnum())

    characters = edits = scored = incorrect = 0
    for row in rows:
        reference = letters(row['reference'])
        if not reference:
            continue
        predicted = letters(row[engine])
        characters += len(reference)
        edits += edit_distance(reference, predicted)
        incorrect += reference != predicted
        scored += 1
    return dict(edits=edits, reference_characters=characters,
                cer=edits/characters if characters else None,
                regions_scored=scored, regions_with_errors=incorrect)


def compare(spec, *, highres=False):
    """Compare crop readers. Does not time detection or run page-level QA."""
    from manga_ai.engine import read_image
    from manga_ai.baberu_ocr import read
    from manga_ai.koharu_highres import ocr_input
    from manga_ai.ocr_highres import read_region
    results=[]
    for page in spec['pages']:
        path=Path(page['manifest']).resolve();m=validate_manifest(read_json(path));image=read_image(path.parent/'original.png')
        if image.shape[:2]!=(m['height'],m['width']):raise ValueError('Image does not match manifest')
        if highres and not m.get('koharu_highres'):
            raise ValueError('HighRes comparison requires HighRes page evidence')
        regions={r['id']:r for r in m['regions']}
        for rid,reference in page['references'].items():
            if rid not in regions or not isinstance(reference,str) or not normalize(reference):raise ValueError('Invalid reference: '+str(rid))
            region=regions[rid]
            x,y,w,h=region['box']
            raw=image[y:y+h,x:x+w]
            start=time.monotonic()
            candidate=read(ocr_input(raw,m,region) if highres else raw)
            results.append({'manifest':str(path),'region_id':rid,'reference':reference,'tesseract':region.get('source',''),
                            'baberu':candidate,'baberu_ms':round((time.monotonic()-start)*1000)})
            if highres:
                start=time.monotonic()
                _,chosen,trace=read_region(raw,m,region,read)
                results[-1].update(highres=chosen, highres_trace=trace,
                                   highres_ms=round((time.monotonic()-start)*1000))
    totals={}
    for engine in (('tesseract','baberu','highres') if highres else ('tesseract','baberu')):
        edits=sum(edit_distance(normalize(r['reference']),normalize(r[engine])) for r in results)
        characters=sum(len(normalize(r['reference'])) for r in results)
        totals[engine]={'edits':edits,'reference_characters':characters,'cer':edits/characters if characters else None}
        if highres:
            totals[engine]['regions_with_errors']=sum(
                normalize(r[engine]) != normalize(r['reference']) for r in results)
            totals[engine]['letters_and_digits']=text_metrics(results, engine)
    return {'method':'same region crop, NFKC and whitespace normalized CER; depends on supplied references',
            'totals':totals,'rows':results}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('reference_json',type=Path);parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--highres',action='store_true',
                        help='Compare the original and adaptive Japanese reader on the same HighRes crops')
    args=parser.parse_args()
    if args.out.exists():raise FileExistsError('Output exists: '+str(args.out))
    result=compare(read_json(args.reference_json),highres=args.highres);write_json(args.out,result)
    print(json.dumps({'rows':len(result['rows']),'totals':result['totals']},ensure_ascii=False))

if __name__=='__main__':main()
