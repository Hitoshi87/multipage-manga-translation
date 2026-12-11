"""Generate an original illustrated development story with unsigned proposals."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from manga_ai.translation.evidence import revision
from tools.rc_editor import write_json


PAGES = (
    ('p01', 1, 1, '灯台守の名は蓮。', 'Keeper at the lighthouse'),
    ('p02', 1, 2, '蓮は「レン兄」と呼ばれている。', 'A familiar nickname'),
    ('p03', 1, 3, '潮時計を合わせて。', 'Set the tide clock'),
    ('p04', 1, 4, '澪は蓮を兄さんと呼ぶ。', 'A family relationship'),
    ('p05', 1, 5, '澪、先に見に行って。', 'Ren speaks to Mio'),
    ('p06', 2, 1, '兄さん、灯りが消えた。', 'Mio speaks to Ren'),
    ('p07', 2, 2, '仕事中は班長と呼んで。', 'A change in how they address each other'),
    ('p08', 2, 3, '蓮、潮時計を見て。', 'A voice in the fog'),
    ('p09', 2, 4, 'それ、見せてくれる？', 'Someone calls across the quay'),
    ('p10', 2, 5, 'レン兄、潮時計はまだ動いてる。', 'An object carried from book one'),
    ('p11', 2, 6, '扉の向こうはまだ見えない。', 'The door is still shut'),
    ('p12', 2, 7, '扉の奥に星図があった。', 'The discovery'),
)
CASES = (
    ('name', 'p08', None, 'ren'), ('alias', 'p10', 'mio', 'ren'),
    ('term', 'p10', 'mio', 'ren'), ('relationship', 'p06', 'mio', 'ren'),
    ('mio-ren', 'p06', 'mio', 'ren'), ('ren-mio', 'p05', 'ren', 'mio'),
    ('address-change', 'p10', 'mio', 'ren'), ('unknown-speaker', 'p08', None, 'ren'),
    ('unknown-addressee', 'p09', 'mio', None), ('past-volume', 'p10', 'mio', 'ren'),
    ('unrevealed-event', 'p11', 'mio', 'ren'),
)


def panel(path, heading, number):
    screen = Image.new('RGB', (760, 480), '#e8ecec')
    draw = ImageDraw.Draw(screen)
    draw.rectangle((24, 24, 736, 456), fill='#e1e8db', outline='#151d24', width=4)
    draw.ellipse((562, 262, 711, 449), fill='#a1b9b5', outline='#466867', width=4)
    draw.polygon([(578, 388), (651, 388), (632, 239), (599, 239)], fill='#f5eee0', outline='#1d3335', width=3)
    draw.polygon([(589, 240), (640, 240), (614, 212)], fill='#9a552d')
    for x, color in ((146, '#45586c'), (308, '#843b34')):
        draw.ellipse((x, 278, x + 58, 336), fill='#eed9b4', outline='#26383f', width=2)
        draw.polygon([(x - 12, 408), (x + 72, 408), (x + 52, 337), (x + 8, 337)], fill=color)
    draw.rounded_rectangle((60, 52, 700, 184), radius=29, fill='white', outline='#25323d', width=3)
    draw.text((88, 91), heading, fill='#111a23', font=ImageFont.load_default(size=25))
    draw.text((88, 147), str(number), fill='#2d4e55', font=ImageFont.load_default(size=17))
    screen.save(path)


def prepare(root):
    root.mkdir(parents=True)
    (root / 'pages').mkdir()
    sources = {}

    def position(ident):
        return sources[ident]['position']

    for ident, volume, page, text, heading in PAGES:
        image = f'pages/{ident}.png'
        panel(root / image, heading, page)
        sources[ident] = {'edition': 'source', 'position': [volume, 1, page], 'ordinal': page,
                          'source_page': f'{ident}.png', 'page_id': ident, 'segment_id': ident + '-bubble',
                          'project': f'volume{volume}.json', 'region_id': 'B001', 'text': text,
                          'image': image, 'image_sha256': sha256((root / image).read_bytes()).hexdigest(),
                          'revision': revision(text)}
    sources['p01']['reference_parent'] = sources['p03']['reference_parent'] = 'source-chapter'
    for ident, source, text in (
        ('ref-a', 'p01', sources['p01']['text']), ('ref-b', 'p03', sources['p03']['text']),
        ('ref-tie', 'p03', sources['p03']['text']), ('ref-extra', 'p04', '船は来週出発する。'),
    ):
        row = sources[source]
        image = f'pages/{ident}.png'
        panel(root / image, 'Reference edition', row['ordinal'])
        sources[ident] = {**row, 'edition': 'reference', 'reference_parent': 'reference-chapter',
                          'page_id': ident, 'segment_id': ident + '-bubble', 'source_page': ident + '.png',
                          'text': text, 'revision': revision(text), 'image': image,
                          'image_sha256': sha256((root / image).read_bytes()).hexdigest()}

    proposals = []
    for ident, evidence, kind, subject, obj, value, end in (
        ('ren-name', 'p01', 'character', 'ren', '蓮', 'Ren', None),
        ('ren-alias', 'p02', 'alias', 'ren', 'レン兄', 'anh Ren', None),
        ('clock', 'p03', 'term', '潮時計', '', 'đồng hồ thủy triều', None),
        ('siblings', 'p04', 'relationship', 'mio', 'ren', 'Em gái gọi anh trai', None),
        ('ren-to-mio', 'p05', 'address', 'ren', 'mio', 'anh → em', None),
        ('mio-to-ren', 'p04', 'address', 'mio', 'ren', 'em → anh', 'p07'),
        ('mio-captain', 'p07', 'address', 'mio', 'ren', 'tôi → tổ trưởng', None),
        ('star-chart', 'p12', 'event', 'room', '扉', 'Có bản đồ sao sau cánh cửa', None),
    ):
        proposals.append({'id': ident, 'evidence': evidence, 'kind': kind, 'subject': subject,
                          'object': obj, 'value': value, 'known_at': position(evidence),
                          'valid_from': position(evidence), 'valid_until': position(end) if end else None})
    write_json(root / 'development.json', {
        'schema': 1, 'split': 'development', 'series': 'the-tide-lantern', 'edition': 'source',
        'order_revision': 'original-order-v1',
        'permission': 'Original text and procedural illustrations created for this local evaluation.',
        'reference_edition': 'reference', 'reference_parent_pairs': {'source-chapter': 'reference-chapter'},
        'sources': sources, 'proposals': proposals,
        'cases': [{'id': label, 'stratum': label, 'source': source, 'speaker': speaker, 'addressee': listener}
                  for label, source, speaker, listener in CASES],
    })


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='New standalone directory')
    prepare(parser.parse_args().output)
