import tempfile
import unittest
import zipfile
from pathlib import Path

from manga_ai.io import import_text, parse_translations


def _write_minimal_xlsx(path: Path, shared_strings: list[str], rows: list[list[tuple[str, str]]]):
    ss_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + "".join(f"<si><t>{s}</t></si>" for s in shared_strings)
        + "</sst>"
    )
    row_xml = []
    for r_idx, cols in enumerate(rows, 1):
        c_xml = []
        for ctype, val in cols:
            if ctype == "s":
                c_xml.append(f'<c t="s"><v>{val}</v></c>')
            elif ctype == "inlineStr":
                c_xml.append(f'<c t="inlineStr"><is><t>{val}</t></is></c>')
            else:
                c_xml.append(f'<c><v>{val}</v></c>')
        row_xml.append(f'<row r="{r_idx}">' + "".join(c_xml) + "</row>")
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>" + "".join(row_xml) + "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/sharedStrings.xml", ss_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)


class XlsxImportTests(unittest.TestCase):
    def test_imports_multi_column_scanlation_xlsx_with_repeated_page_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            xlsx = Path(tmp) / "chapter.xlsx"
            _write_minimal_xlsx(
                xlsx,
                ["こんにちは", "Xin chào!", "ありがとう", "Cảm ơn nhé!", "またね", "Hẹn gặp lại."],
                [
                    [("n", "1"), ("s", "0"), ("s", "1")],
                    [("n", "1"), ("s", "2"), ("s", "3")],
                    [("inlineStr", "Trang 2"), ("s", "4"), ("s", "5")],
                ],
            )
            parsed = parse_translations(import_text(xlsx))
            self.assertTrue(parsed["marked"])
            self.assertEqual(parsed["pages"], {"1": ["Xin chào!", "Cảm ơn nhé!"], "2": ["Hẹn gặp lại."]})
            from manga_ai.cli import dispatch

            for path in (xlsx, Path(tmp)):
                with self.subTest(path=path):
                    result = dispatch({'operation': 'import', 'path': str(path)})
                    self.assertEqual(parse_translations(result['text'])['pages'], parsed['pages'])


if __name__ == "__main__":
    unittest.main()
