"""Release boundaries: portable runtime, no weights/private data or symlink escape."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('build_source_bundle', Path(__file__).resolve().parents[1] / 'scripts/build_source_bundle.py')
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


class SourceBundleTests(unittest.TestCase):
    def put(self, root, name, content='sample'):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        return path

    def manifest(self, root, *names):
        policy = 'tools/eval_pages.json'
        self.put(root, policy, (bundle.ROOT / policy).read_text())
        self.put(root, bundle.MANIFEST, '\n'.join([bundle.MANIFEST, policy, *names]) + '\n')

    def test_includes_runtime_metadata_and_portable_checks_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            for name in ('README.md', 'Photoshop_ApplyAddressReview.jsx', 'manga_ai/engines/flat_finish.py', 'models/manifest.json',
                         'scripts/core.jsxinc', 'scripts/lettering_styles.jsxinc', 'scripts/style_manager.jsxinc',
                         'scripts/dialogue_policy.jsxinc', 'scripts/address_review.jsxinc', 'scripts/redraw_tools.jsxinc',
                         'scripts/batch_editor.jsxinc',
                         'tests/test_contract.py', 'tests/photoshop_engine_smoke.jsx',
                         'docs/validation/photoshop-smoke.example.json'):
                self.put(root, name)
            self.manifest(root, *(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()))
            expected = {p.relative_to(root).as_posix() for p in bundle.source_files(root)}
            self.assertEqual(len(expected), 16)
            self.assertIn('scripts/lettering_styles.jsxinc', expected)
            self.assertIn('scripts/style_manager.jsxinc', expected)
            self.assertIn('scripts/dialogue_policy.jsxinc', expected)
            self.assertIn('scripts/address_review.jsxinc', expected)
            self.assertIn('scripts/redraw_tools.jsxinc', expected)
            self.assertIn('scripts/batch_editor.jsxinc', expected)
            self.assertIn('Photoshop_ApplyAddressReview.jsx', expected)
            self.assertIn('models/manifest.json', expected)
            self.assertIn('tests/photoshop_engine_smoke.jsx', expected)

    def test_private_data_weights_and_historical_runners_are_not_exported(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            for name in ('models/big.onnx', 'work/source.jpg', 'output/chapter.psd', '.env',
                         'manga_ai/__pycache__/bad.py', 'scripts/engine_1107.py',
                         'tests/photoshop_flat_finish_native.jsx', 'tests/test_shadow_v2_components.py',
                         'docs/implementation/internal.md', 'docs/runtime/private.json', 'tests/test_scratch.py',
                         'manga_ai/secret.py', 'requirements-scratch.txt', 'tools/phase1b/key.json'):
                self.put(root, name)
            self.manifest(root)
            self.assertEqual(bundle.source_files(root), [root / bundle.MANIFEST, root / 'tools/eval_pages.json'])

    def test_symlinked_file_and_parent_cannot_export_external_content(self):
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as outside:
            root, external = Path(temp), Path(outside)
            secret = self.put(external, 'secret.py', 'private')
            (root / 'README.md').symlink_to(secret)
            (root / 'docs').symlink_to(external, target_is_directory=True)
            (root / 'manga_ai').mkdir()
            (root / 'manga_ai/leak.py').symlink_to(secret)
            for name in ('README.md', 'docs/secret.py', 'manga_ai/leak.py',
                         '../outside', '/etc/passwd', 'C:/private', 'scripts/../outside'):
                self.manifest(root, name)
                with self.subTest(name=name), self.assertRaises(ValueError):
                    bundle.source_files(root)
            self.manifest(root, 'missing.py')
            with self.assertRaises(FileNotFoundError):
                bundle.source_files(root)

    def test_release_rejects_credential_in_allowed_text(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            self.manifest(root, 'README.md')
            self.put(root, 'README.md', 'sk-' + 'X' * 24)
            with self.assertRaisesRegex(ValueError, 'Potential credential'):
                bundle.audit(root)
            self.put(root, 'README.md', '/Users/' + 'example/private')
            with self.assertRaisesRegex(ValueError, 'Personal absolute path'):
                bundle.audit(root)

    def test_release_includes_frozen_split_and_portable_review_tool(self):
        root = bundle.ROOT
        paths = {p.relative_to(root).as_posix() for p in bundle.source_files(root)}
        self.assertTrue({'tools/eval_pages.json', 'tools/rereview_failed.py',
                         'tests/test_translation_rereview_failed.py'} <= paths)
        self.assertFalse(any(name.startswith(('docs/research/', 'docs/implementation/',
                                              'docs/plans/', 'work/', 'tools/phase1b/')) for name in paths))

    def test_large_source_is_rejected_before_packaging(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            self.put(root, 'README.md', 'x' * (5*1024*1024 + 1))
            self.manifest(root, 'README.md')
            with self.assertRaisesRegex(ValueError, 'large source'):
                bundle.audit(root)

    def test_manifest_hashes_describe_exact_content(self):
        import hashlib
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            file = self.put(root, 'README.md', 'Tiếng Việt')
            self.manifest(root, 'README.md')
            _, report = bundle.audit(root)
            self.assertEqual(report['count'], 3)
            self.assertEqual(report['bytes'], sum((root / name).stat().st_size for name in ('README.md', bundle.MANIFEST, 'tools/eval_pages.json')))
            self.assertEqual(report['files'][0]['sha256'], hashlib.sha256(file.read_bytes()).hexdigest())
