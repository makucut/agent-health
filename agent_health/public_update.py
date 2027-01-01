"""Fetch a public skill set once, then publish reviewed links under the AH lock."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from .assemble import relative
from .bindings import profile, tracked, write


def digest(directory):
    h = hashlib.sha256()
    for p in sorted(directory.rglob('*')):
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            raise ValueError('unsupported skill file')
        if p.is_file():
            h.update(json.dumps([str(p.relative_to(directory)), p.stat().st_mode & 0o111,
                                 hashlib.sha256(p.read_bytes()).hexdigest()]).encode())
    return h.hexdigest()


def fetch(repo, names, stage):
    if not (re.fullmatch(r'[\w.-]+/[\w.-]+', repo) or Path(repo).is_absolute()):
        raise ValueError('use owner/repository or an absolute reviewed checkout')
    env = {k: os.environ[k] for k in ('PATH', 'LANG', 'TMPDIR') if k in os.environ}
    env.update(HOME=str(stage), CI='1', GIT_TERMINAL_PROMPT='0',
               npm_config_cache=str(Path.home()/'.npm'))
    runner = os.getenv('AH_SKILLS_CLI', 'skills@1.12.2')
    subprocess.run(['npx', '--yes', runner, 'add', repo, '--skill', *names,
                    '--agent', 'opencode', '--copy', '-y'], cwd=stage, env=env,
                   stdin=subprocess.DEVNULL, capture_output=True, timeout=180, check=True)


def update(workspace, source, repo, dry_run=False):
    local = workspace is None
    cfg = json.loads(profile().read_text()) if local else {}
    root = Path(cfg['workspace'] if local else workspace).resolve(strict=True)
    index = Path(cfg['index']) if local else root/'index'
    manifest = index/'skill-sources.json'
    roles_file = index/'roles.json'
    global_dir = Path.home()/'.agents'
    if (root in (Path.home(), Path('/')) or root.is_relative_to(global_dir)
            or (root/'.ready').exists() or manifest.resolve()!=manifest
            or roles_file.resolve()!=roles_file or index.is_relative_to(global_dir)
            or (local and profile().is_symlink())):
        raise ValueError('use a source workspace')
    with roles_file.open() as handle, tempfile.TemporaryDirectory() as temp:
        fcntl.flock(handle, fcntl.LOCK_EX)
        if local and json.loads(profile().read_text()) != cfg:
            raise ValueError('profile changed')
        roles = json.load(handle)
        plan = json.loads(manifest.read_text())
        spec = plan['sources'][source]
        if plan['schema'] != 1:
            raise ValueError('unsupported skill source schema')
        if spec['visibility'] != 'public':
            raise ValueError('only public sources can be updated with npx; for private sources use ah skills sync and ah skills restore')
        if source in plan.get('revisions', {}):
            raise ValueError('Git-pinned source: use ah skills sync and ah skills restore')
        old = Path(cfg['sources'][source]) if local else root/relative(spec['root'])
        if old.resolve()!=old or old.is_relative_to(global_dir) or old in (Path('/'), Path.home()):
            raise ValueError('unsafe source')
        allowed = {relative(d)/'.agents/skills' for d in roles.values()}
        allowed.update(relative(d) for d in plan.get('collections', []))
        links = {}
        skipped = []
        for link, ref in plan['links'].items():
            if not ref.startswith(source+'/'):
                continue
            rel = relative(link)
            key = relative(ref.split('/',1)[1])
            if (rel.parent not in allowed or rel.name != key.name or
                    not re.fullmatch('[a-z0-9][a-z0-9_-]*', key.name)):
                raise ValueError('invalid mapping: '+link)
            links[root/rel] = key
        names = sorted({key.name for key in links.values()})
        if len(names)!=len(set(links.values())):
            raise ValueError('ambiguous skill name')
        if not names:
            raise ValueError('no configured skills for this source')
        stage = Path(temp).resolve()
        fetch(repo, names, stage)
        bundle = stage/'bundle'
        for key in set(links.values()):
            src = stage/'.agents/skills'/key.name
            if src.resolve()!=src or not (src/'SKILL.md').is_file():
                raise ValueError('missing public skill: '+key.name)
            if not (src/'SKILL.md').read_text().strip():
                raise ValueError('empty skill')
            digest(src)
            shutil.copytree(src, bundle/key)
        revision = digest(bundle)
        new = root/'.ah-public'/revision
        if new.resolve()!=new or (new.exists() and digest(new)!=revision):
            raise ValueError('modified release directory')
        if old.parent==new.parent and old.exists() and digest(old)!=old.name:
            raise ValueError('local edits in managed source')
        changes = {}
        for dest,key in links.items():
            previous = old/key
            if dest.is_symlink() and previous.exists() and dest.resolve()==previous:
                # Preserve aliases that point through a shared skill collection.
                direct = (dest.parent/os.readlink(dest)).absolute()
                if any(Path(os.path.normpath(direct))==other for other in links):
                    continue
            elif dest.is_symlink() or (dest.exists() and
                    (not dest.is_dir() or not previous.is_dir() or digest(dest)!=digest(previous))):
                raise ValueError('preserved conflicting skill: '+str(dest.relative_to(root)))
            elif not dest.exists() and local and not dest.parents[2].is_dir():
                skipped.append(str(dest.relative_to(root)))
                continue
            physical = dest.parent.resolve()/dest.name
            if physical.is_relative_to(global_dir) or (physical!=dest and
                    not (local and dest.is_symlink() and dest.resolve()==previous)):
                raise ValueError('redirected destination: '+str(dest.relative_to(root)))
            if not dest.is_symlink() or dest.resolve()!=new/key:
                changes[physical]=new/key
        report = dict(skills=names, links=len(links), changed=len(changes),
                      skipped=skipped, revision=revision, dry_run=dry_run)
        if dry_run or (not changes and new==old and new.exists()):
            return report
        if local:
            cfg['sources'][source] = str(new)
        else:
            spec['root'] = str(new.relative_to(root))
        file = profile() if local else manifest
        data = (json.dumps(cfg if local else plan, indent=2, ensure_ascii=False)+'\n').encode()
        files = {file:data}
        checks = None if local else tracked(index,manifest,data)
        if checks:
            files[index.parent/'SHA256SUMS']=checks
        if not new.exists():
            new.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=new.parent) as tmp:
                candidate = Path(tmp)/'release'
                shutil.copytree(bundle,candidate)
                candidate.rename(new)
        undo = []
        originals = {}
        try:
            for path,target in changes.items():
                path.parent.mkdir(parents=True,exist_ok=True)
                with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                    link = Path(tmp)/'link'
                    link.symlink_to(os.path.relpath(target,path.parent))
                    backup = None
                    if path.exists() or path.is_symlink():
                        backup = Path(tempfile.mkdtemp(prefix='.ah-backup-',dir=path.parent))/path.name
                        path.rename(backup)
                    undo.append((path,backup))
                    link.rename(path)
            for dest,key in links.items():
                if str(dest.relative_to(root)) not in skipped and dest.resolve()!=new/key:
                    raise ValueError('link verification failed')
            for path,value in files.items():
                originals[path]=path.read_bytes()
                write(path,value)
        except BaseException:
            for path,backup in reversed(undo):
                path.unlink(missing_ok=True)
                if backup:
                    backup.rename(path)
                    backup.parent.rmdir()
            for path,value in originals.items():
                if path.read_bytes()!=value:
                    write(path,value)
            raise
        for _,backup in undo:
            if backup:
                shutil.rmtree(backup.parent)
        return report
