import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_health.assemble import assemble
from agent_health.public_update import update


class Updates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.w = Path(tmp.name).resolve()
        idx = self.w/'index'
        idx.mkdir()
        self.roles = {'a':'roles/a','b':'roles/b'}
        (idx/'roles.json').write_text(json.dumps(self.roles))
        self.links = {d+'/.agents/skills/sample':'source/sample' for d in self.roles.values()}
        self.manifest = idx/'skill-sources.json'
        self.manifest.write_text(json.dumps(dict(schema=1, collections=[], links=self.links,
            sources=dict(source=dict(root='public', visibility='public'),
                         secret=dict(root='shared', visibility='private')))))
        self.file = self.w/'roles/a/.agents/skills/sample/SKILL.md'
        self.version = 'one'
        def fetch(repo, names, stage):
            d = stage/'.agents/skills/sample'
            d.mkdir(parents=True)
            (d/'SKILL.md').write_text(self.version)
        mock = patch('agent_health.public_update.fetch',side_effect=fetch)
        self.fetch = mock.start()
        self.addCleanup(mock.stop)

    def apply(self, **kw):
        return update(self.w, 'source', 'org/repo', **kw)

    def test_preview_apply_cold_restore(self):
        self.assertEqual(self.apply(dry_run=True)['changed'],2)
        self.assertFalse(self.file.exists())
        self.apply()
        self.assertEqual(self.fetch.call_count,2)
        self.assertEqual(self.apply()['changed'],0)
        self.version='two'
        self.apply()
        self.file.parent.unlink()
        assemble(self.w)
        assemble(self.w,check=True)
        self.assertEqual(self.file.read_text(),'two')

    def test_private_and_drift(self):
        with self.assertRaises(ValueError):
            update(self.w,'secret','org/repo')
        self.fetch.assert_not_called()
        self.apply()
        self.file.write_text('local')
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(self.file.read_text(),'local')

    def test_private_and_pinned_guidance_without_fetch(self):
        plan = json.loads(self.manifest.read_text())
        plan['revisions'] = {'source': 'a' * 40}
        self.manifest.write_text(json.dumps(plan))
        before = self.manifest.read_bytes()
        for alias in ('source', 'secret'):
            for preview in (True, False):
                with self.subTest(alias=alias, preview=preview):
                    with self.assertRaisesRegex(ValueError, 'ah skills sync.*ah skills restore'):
                        update(self.w, alias, 'org/repo', preview)
        self.fetch.assert_not_called()
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertFalse(self.file.exists())

    def test_bad_mapping_and_redirect_are_preserved(self):
        original = json.loads(self.manifest.read_text())
        bad = dict(original, links={'roles/a/outside/sample': 'source/sample'})
        self.manifest.write_text(json.dumps(bad))
        with self.assertRaisesRegex(ValueError, 'invalid mapping'):
            self.apply()
        self.fetch.assert_not_called()
        self.manifest.write_text(json.dumps(original))
        target = self.w / 'neighbor'
        target.mkdir()
        parent = self.file.parents[2]
        parent.parent.mkdir(parents=True)
        parent.symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'redirected destination'):
            self.apply()
        self.assertEqual(list(target.iterdir()), [])
        self.assertTrue(parent.is_symlink())

    def test_rollback(self):
        self.apply()
        self.version='two'
        with patch('agent_health.public_update.write',side_effect=OSError):
            with self.assertRaises(OSError):
                self.apply()
        assemble(self.w,check=True)
        self.assertEqual(self.file.read_text(),'one')

    def test_unmanaged_copy(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text('local')
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(self.file.read_text(),'local')
