import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_health.assemble import assemble
from agent_health.bindings import edit, write


class Bindings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.index = self.root / 'index'
        self.index.mkdir()
        (self.index/'roles.json').write_text('{"a":"roles/a","b":"roles/b"}')
        for role in ('a', 'b'):
            (self.root/'roles'/role).mkdir(parents=True)
        self.manifest = self.index/'skill-sources.json'
        self.manifest.write_text(json.dumps(dict(schema=1, sources={
            'private': dict(root='share',visibility='private'),
            'public': dict(root='tools',visibility='public')},
            revisions={'private':'0'*40}, collections=[], links={})))
        self.sums = self.root/'SHA256SUMS'
        self.sums.write_text(self.checksum())

    def checksum(self):
        return hashlib.sha256(self.manifest.read_bytes()).hexdigest()+'  index/skill-sources.json\n'

    def call(self, op, role='a', **kwargs):
        return edit(op,self.root,name='demo',role=role,**kwargs)

    def test_lifecycle(self):
        self.call('create',dry_run=True)
        self.assertFalse((self.root/'share').exists())
        self.call('create')
        self.call('link','b')
        self.assertFalse(self.call('link','b')['config_changed'])
        self.assertEqual(assemble(self.root,check=True)['private'],2)
        self.call('rm')
        self.assertTrue((self.root/'roles/b/.agents/skills/demo/SKILL.md').is_file())
        self.assertEqual(assemble(self.root,check=True)['private'],1)
        self.call('rm','b')
        self.assertEqual(assemble(self.root)['created'],0)
        self.assertTrue((self.root/'share/library/demo/SKILL.md').is_file())
        self.assertEqual(self.sums.read_text(),self.checksum())

    def test_public_and_conflict(self):
        d=self.root/'tools/demo'
        d.mkdir(parents=True)
        (d/'SKILL.md').touch()
        self.call('link',source='public/demo')
        self.assertEqual(assemble(self.root,check=True)['public'],1)
        dest=self.root/'roles/a/.agents/skills/demo'
        dest.unlink()
        dest.mkdir()
        with self.assertRaises(ValueError):
            self.call('rm')
        self.assertTrue(dest.is_dir())
        with self.assertRaises(ValueError):
            self.call('link','b',source='public/../demo')

    def test_failed_write_rolls_back(self):
        before=self.manifest.read_bytes()
        def fail(path, data):
            if path==self.sums:
                raise OSError()
            write(path,data)
        with patch('agent_health.bindings.write',side_effect=fail), self.assertRaises(OSError):
            self.call('create')
        self.assertEqual(self.manifest.read_bytes(),before)
        self.assertFalse((self.root/'roles/a/.agents/skills/demo').is_symlink())
        self.assertFalse((self.root/'share/library/demo').exists())

    def test_pin(self):
        self.call('create')
        def git(*args):
            subprocess.run(['git','-C',str(self.root/'share'),*args],check=True,capture_output=True)
        git('init','-q')
        git('add','library')
        git('-c','user.name=Example','-c','user.email=example@invalid','commit','-qm','sample')
        result=edit('sync',self.root)
        self.assertEqual(json.loads(self.manifest.read_text())['revisions']['private'],result['revision'])
        (self.root/'share/library/demo/SKILL.md').write_text('edited')
        with self.assertRaises(ValueError):
            edit('sync',self.root)
