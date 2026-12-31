import json
import tempfile
import unittest
from pathlib import Path
from agent_health.assemble import assemble


class Restore(unittest.TestCase):
    def test_preflight_and_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/'index').mkdir()
            (root/'index/roles.json').write_text('{"a":"roles/a"}')
            source = root/'sources/example'
            source.mkdir(parents=True)
            (source/'SKILL.md').touch()
            plan = dict(schema=1, collections=[], sources={
                "local": {"visibility":"private", "root":"sources"}},
                links={"roles/a/.agents/skills/example":"local/example"})
            manifest = root/'index/skill-sources.json'
            dest = root/next(iter(plan['links']))
            for bad in ['../outside/example', '.agents/skills/example', 'other/.agents/skills/example']:
                manifest.write_text(json.dumps(dict(plan, links={**plan['links'],bad:'local/example'})))
                with self.assertRaises(ValueError):
                    assemble(root)
                self.assertFalse(dest.exists())
            manifest.write_text(json.dumps(plan))
            (root/'roles').mkdir()
            (root/'roles/a').symlink_to(root/'sources')
            with self.assertRaises(ValueError):
                assemble(root)
            (root/'roles/a').unlink()
            self.assertEqual(assemble(root, dry_run=True)['created'],0)
            self.assertEqual(assemble(root)['created'],1)
            self.assertTrue(dest.samefile(source))
            self.assertEqual(assemble(root, check=True)['created'],0)
            dest.unlink()
            dest.symlink_to('missing')
            with self.assertRaises(ValueError):
                assemble(root)
            self.assertEqual(dest.readlink(), Path('missing'))
