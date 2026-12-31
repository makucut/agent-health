"""Edit the same relative link map that skills restore consumes. No Git writes."""
import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path

from .assemble import relative


def profile():
    return Path.home()/".config/agent-health/skills-workspace.json"


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            if path.exists():
                tmp.chmod(path.stat().st_mode & 0o777)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def tracked(index, filename, data):
    checks = index.parent/'SHA256SUMS'
    if checks.is_symlink():
        raise ValueError('unsafe checksum file')
    if not checks.exists():
        return None
    before = hashlib.sha256(filename.read_bytes()).hexdigest()
    after = hashlib.sha256(data).hexdigest()
    key = '  index/skill-sources.json\n'
    text = checks.read_text()
    if text.count(key) != 1 or before+key not in text:
        raise ValueError('skill manifest changed outside AH; review checksums first')
    return text.replace(before+key, after+key).encode()


def source_path(ref, plan, roots, root):
    relative(ref)
    alias, key = ref.split('/', 1)
    spec = plan['sources'][alias]
    base = Path(roots[alias]).resolve() if alias in roots else root/relative(spec['root'])
    target = base/relative(key)
    entry = target/'SKILL.md'
    if entry.resolve() != entry or base == Path.home() or target.is_relative_to(Path.home()/'.agents'):
        raise ValueError('unsafe source path')
    return target


def refresh(plan, roots, alias):
    repo = Path(roots[alias])
    def git(*args):
        return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL)
    rev = git('rev-parse','HEAD').decode().strip()
    for ref in set(plan['links'].values()):
        if ref.startswith(alias+'/'):
            key = ref.split('/',1)[1]
            relative(key)
            git('cat-file','-e',rev+':'+key+'/SKILL.md')
            if git('status','--porcelain','--',key):
                raise ValueError('commit skill edits first: '+ref)
    for rule in plan.get('pinned_files',[]):
        if rule['alias'] == alias and hashlib.sha256(git('show',rev+':'+rule['source'])).hexdigest()!=rule['sha256']:
            raise ValueError('pinned file changed; review separately')
    plan['revisions'][alias] = rev
    return rev


def edit(action, workspace=None, *, name=None, role=None, source=None, dry_run=False):
    if workspace is None and not profile().is_file():
        raise ValueError('pass --workspace or configure a local workspace profile')
    if workspace is None:
        cfg = json.loads(profile().read_text())
        if not all(Path(v).is_absolute() for v in [cfg['workspace'],cfg['index'],*cfg['sources'].values()]):
            raise ValueError('profile requires absolute paths')
        root = Path(cfg['workspace']).resolve(strict=True)
        index = Path(cfg['index']).resolve(strict=True)
        roots = cfg['sources']
    else:
        root = Path(workspace).resolve(strict=True)
        index = root/'index'
        roots = {}
    if root.is_relative_to(Path.home()/'.agents') or root in (Path.home(),Path('/')) or index.is_symlink() or (index/'roles.json').is_symlink():
        raise ValueError('invalid workspace')
    if (root/'.ready').exists() and action != 'list':
        raise ValueError('edit the source workspace, not a restored snapshot')
    with (index/'roles.json').open() as roles_file:
        fcntl.flock(roles_file,fcntl.LOCK_EX)
        roles = json.load(roles_file)
        file = index/'skill-sources.json'
        if file.is_symlink():
            raise ValueError('unsafe manifest')
        original = file.read_bytes()
        plan = json.loads(original)
        if plan['schema'] != 1 or len(set(roles.values())) != len(roles):
            raise ValueError('unsupported schema')
        links = plan['links']
        if role is not None and role not in roles:
            raise ValueError('unknown role')
        private = plan.get('private_source','private')
        if action=='list':
            return {k:v for k,v in links.items() if role is None or k.startswith(roles[role]+'/.agents/skills/')}
        result = dict(action=action, dry_run=dry_run)
        create = add = remove = False
        if action=='sync':
            alias = source or private
            if alias not in plan['revisions']:
                raise ValueError('unknown revision')
            if alias not in roots:
                roots[alias] = root/relative(plan['sources'][alias]['root'])
            result.update(source=alias, revision=refresh(plan,roots,alias))
        else:
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}',name) or not re.fullmatch('[a-z0-9-]+',role):
                raise ValueError('invalid skill or role')
            directory = root/relative(roles[role])
            dest = directory/'.agents/skills'/name
            if not directory.is_dir() or dest.parent.resolve()!=dest.parent or dest.is_relative_to(Path.home()/'.agents'):
                raise ValueError('missing or redirected role directory')
            key = dest.relative_to(root).as_posix()
            old = links.get(key)
            library = private+'/'+plan['sources'][private].get('library','library')+'/'+name
            if action=='create' and private in roots and not Path(roots[private]).is_dir():
                raise ValueError('private repository missing')
            if plan['sources'][private]['visibility'] != 'private':
                raise ValueError('expected private source')
            if action=='rm':
                if not old:
                    raise ValueError('not managed; no changes')
                ref = old
            elif action=='create':
                ref = library
            elif action=='link':
                choices = {v for v in links.values() if v.endswith('/'+name)}
                default = library
                if (source_path(default,plan,roots,root)/'SKILL.md').is_file():
                    choices.add(default)
                if not source and not old and len(choices)!=1:
                    raise ValueError('specify --source alias/path/skill; choices: '+', '.join(sorted(choices)))
                ref = source or old or next(iter(choices))
            else:
                raise ValueError('invalid action')
            if not re.fullmatch(r'[a-z0-9-]+/[a-z0-9-]+(?:/[a-z0-9-]+)*',ref) or Path(ref).name!=name:
                raise ValueError('invalid skill source')
            spec = plan['sources'][ref.split('/')[0]]
            if spec.get('prefixes') and not any(ref.split('/',1)[1].startswith(x+'/') for x in spec['prefixes']):
                raise ValueError('source outside allowed skill folders')
            target = source_path(ref,plan,roots,root)
            entry = target/'SKILL.md'
            if old and old!=ref:
                raise ValueError('different source already configured')
            if dest.is_symlink():
                if dest.resolve()!=target:
                    raise ValueError('conflicting link preserved')
            elif dest.exists():
                raise ValueError('local files preserved')
            if action=='rm':
                remove = dest.is_symlink()
                del links[key]
            else:
                create = action=='create'
                if create and (target.exists() or old or dest.is_symlink()):
                    raise ValueError('skill already exists; use link')
                if not create and not entry.is_file():
                    raise ValueError('missing SKILL.md')
                add = not dest.is_symlink()
                links[key] = ref
            result.update(role=role,skill=name,source=ref,linked=add,unlinked=remove)
        plan['links'] = dict(sorted(links.items()))
        data = (json.dumps(plan,ensure_ascii=False,indent=2)+'\n').encode()
        sums = tracked(index,file,data)
        result['config_changed'] = data!=original
        if dry_run:
            return result
        with ExitStack() as undo:
            if create:
                target.mkdir(parents=True)
                undo.callback(target.rmdir)
                with entry.open('x') as f:
                    undo.callback(entry.unlink)
                    f.write(f'---\nname: {name}\ndescription: Private {name} workflow for {role}.\n---\n\n# {name}\n')
            if add:
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.symlink_to(os.path.relpath(target,dest.parent))
                undo.callback(dest.unlink)
            if remove:
                link = os.readlink(dest)
                dest.unlink()
                undo.callback(dest.symlink_to,link)
            if data!=original:
                if file.read_bytes()!=original:
                    raise ValueError('manifest changed; retry')
                write(file,data)
                undo.callback(write,file,original)
                if sums is not None:
                    write(index.parent/'SHA256SUMS',sums)
            undo.pop_all()
        return result
