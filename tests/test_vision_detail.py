import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

from manga_ai.runtime.resources import sha256_file
from manga_ai.translation.vision import _numbered_outlines, focused_plan, image_parts, image_plan, public_plan


class VisionDetailTests(unittest.TestCase):
    def test_numbered_detail_sheet_is_mapped_and_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);image=folder/'original.png'
            picture=Image.new('RGB',(300,240),'white');draw=ImageDraw.Draw(picture)
            draw.rectangle((20,30,80,100),fill='black');draw.rectangle((190,100,250,200),fill='black')
            picture.save(image)
            segments=[{'id':'first','page_id':'p','box':[20,30,60,70]},
                      {'id':'second','page_id':'p','box':[190,100,60,100]}]
            state={'pages':[{'page_id':'p','manifest':str(folder/'manifest.json'),
                             'image_digest':sha256_file(image),'segments':segments}]}
            plan=focused_plan(state,segments)
            self.assertEqual([p['mode'] for p in plan],['detail_sheet','detail_sheet'])
            self.assertEqual([(p['cells'][0]['label'],p['cells'][0]['target_id']) for p in public_plan(plan)],
                             [('1','first'),('2','second')])
            self.assertNotIn('image_path',public_plan(plan)[1])
            parts=image_parts(plan);self.assertEqual(len(parts),2)
            encoded=parts[1]['image_url']['url'].split(',',1)[1]
            sheet=Image.open(io.BytesIO(base64.b64decode(encoded)))
            self.assertEqual(sheet.height > sheet.width, True)
            self.assertLessEqual(max(sheet.size), 1280)
            self.assertLess(sheet.convert('L').getextrema()[0],20)

    def test_tall_vertical_bubble_is_not_crushed_to_landscape_355px(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);image=folder/'original.png'
            picture=Image.new('RGB',(600,1200),'white');draw=ImageDraw.Draw(picture)
            draw.rectangle((100,100,280,1000),fill='black')
            picture.save(image)
            seg={'id':'tall','page_id':'p','box':[100,100,180,900]}
            state={'pages':[{'page_id':'p','manifest':str(folder/'manifest.json'),
                             'image_digest':sha256_file(image),'segments':[seg]}]}
            plan=focused_plan(state,[seg])
            parts=image_parts(plan)
            self.assertTrue(parts[0]['image_url']['url'].startswith('data:image/png;base64,'))
            sheet=Image.open(io.BytesIO(base64.b64decode(parts[0]['image_url']['url'].split(',',1)[1])))
            self.assertGreaterEqual(sheet.height, 900)
            self.assertGreater(sheet.height, sheet.width)

    def test_single_crop_does_not_duplicate_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);image=folder/'original.png';Image.new('RGB',(40,40),'white').save(image)
            seg={'id':'s','page_id':'p','box':[5,5,20,20]}
            state={'pages':[{'page_id':'p','manifest':str(folder/'manifest.json'),
                             'image_digest':sha256_file(image),'segments':[seg]}]}
            self.assertEqual(len(image_parts(image_plan(state,{'targets':[seg]},'target_crop'))),1)

    def test_numbered_outline_protects_source_pixels_and_keeps_private_geometry(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'original.png'
            picture = Image.new('RGB', (260, 190), '#ebeadf')
            draw = ImageDraw.Draw(picture)
            segments = [{'id': 'edge', 'page_id': 'p', 'box': [100, 0, 60, 90]},
                        {'id': 'nearby', 'page_id': 'p', 'box': [140, 84, 70, 80]},
                        {'id': 'other', 'page_id': 'p', 'box': [172, 100, 65, 64]}]
            for s in segments:
                x, y, _, _ = s['box']
                draw.line((x, y, x+20, y+20), fill='black', width=2)
            picture.save(path)
            original_hash = sha256_file(path)
            state = {'pages': [{'page_id': 'p', 'manifest': str(folder / 'manifest.json'),
                                'image_digest': original_hash, 'segments': segments}]}
            for mode in ('target_crop', 'page'):
                with self.subTest(mode=mode):
                    plan = image_plan(state, {'targets': segments[1::-1]}, mode)
                    item = plan[0]
                    left, top, _, _ = item['crop_xyxy']
                    self.assertEqual(item['target_ids'], ['nearby', 'edge'])
                    self.assertEqual(item['targets_boxes'], [[140-left,84-top,210-left,164-top],
                                                             [100-left,0-top,160-left,90-top]])
                    self.assertEqual(item['image_sha256'], original_hash)
                    self.assertNotIn('targets_boxes', public_plan(plan)[0])
                    self.assertNotIn('protected_boxes', public_plan(plan)[0])
                    part = image_parts(plan)[0]['image_url']['url']
                    self.assertTrue(part.startswith('data:image/jpeg;base64,'))
                    encoded = Image.open(io.BytesIO(base64.b64decode(part.split(',', 1)[1])))
                    annotated = _numbered_outlines(picture.crop(item['crop_xyxy']), item)
                    self.assertEqual(encoded.size, annotated.size)
                    offset = 24
                    for s in segments:
                        x,y,w,h = s['box']
                        x1 = min(x+w, item['crop_xyxy'][2])
                        source = picture.crop((x,y,x1,y+h))
                        actual = annotated.crop((x-left+offset,y-top+offset,x1-left+offset,y+h-top+offset))
                        self.assertIsNone(ImageChops.difference(source, actual).getbbox())
                    self.assertEqual(annotated.getpixel((100-left+offset, offset-2)), (20, 93, 156))
                    badge = annotated.crop((100-left+offset, offset-20, 117-left+offset, offset-2))
                    colors = {color for _, color in badge.getcolors()}
                    self.assertIn((20, 93, 156), colors)
                    self.assertIn((255, 255, 255), colors)
            self.assertEqual(sha256_file(path), original_hash)

    def test_alpha_stays_png_until_budget_and_then_composites_on_white(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'original.png'
            picture = Image.new('RGBA', (64, 64), (20, 40, 60, 0))
            ImageDraw.Draw(picture).rectangle((24, 24, 39, 39), fill=(20, 40, 60, 255))
            picture.save(path)
            plan = [{'mode': 'page', 'crop_xyxy': [0,0,64,64], 'image_path': path, 'image_sha256': sha256_file(path)}]
            data = image_parts(plan)[0]['image_url']['url']
            self.assertTrue(data.startswith('data:image/png;base64,'))
            self.assertEqual(Image.open(io.BytesIO(base64.b64decode(data.split(',')[1]))).getpixel((0,0))[3], 0)
            with patch('manga_ai.translation.vision.MAX_ALPHA_PNG_BYTES', 32):
                data = image_parts(plan)[0]['image_url']['url']
            self.assertTrue(data.startswith('data:image/jpeg;base64,'))
            photo = Image.open(io.BytesIO(base64.b64decode(data.split(',')[1])))
            self.assertEqual(photo.getpixel((0,0)), (255,255,255))
