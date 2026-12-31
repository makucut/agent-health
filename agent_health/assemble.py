"""Offline, create-only skill links for an isolated role workspace."""
import json
import os
import re
from pathlib import Path


def relative(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9@._/-]+', value):
        raise ValueError("invalid relative path")
    if any(p in ('', '.', '..') for p in value.split('/')):
        raise ValueError("unsafe path: " + value)
    return Path(value)


def assemble(workspace, *, dry_run=False, check=False):
    root = Path(workspace).resolve(strict=True)
    if root.is_relative_to(Path.home()/'.agents') or root == Path.home().resolve() or root == Path(root.anchor):
        raise ValueError("use an isolated workspace")
    index = root / 'index'
    if index.is_symlink() or (index/'roles.json').is_symlink() or (index/'skill-sources.json').is_symlink():
        raise ValueError('redirected index')
    roles = json.loads((index / 'roles.json').read_text())
    plan = json.loads((index / 'skill-sources.json').read_text())
    if plan['schema'] != 1 or not roles:
        raise ValueError("invalid workspace manifest")
    allowed = {relative(d) / '.agents/skills' for d in roles.values()}
    allowed.update(relative(d) for d in plan['collections'])
    pending = []
    counts = {'public': 0, 'private': 0}
    for link, source in plan['links'].items():
        path = relative(link)
        if path.parent not in allowed or path.name != relative(source).name:
            raise ValueError("not a configured skill: " + link)
        alias, key = source.split('/', 1)
        spec = plan['sources'][alias]
        counts[spec['visibility']] += 1
        base = root / relative(spec['root'])
        target = base / relative(key)
        entry = target / 'SKILL.md'
        if entry.resolve() != entry or not entry.is_file():
            raise ValueError("missing or redirected skill: " + source)
        dest = root / path
        if dest.parent.resolve() != dest.parent or dest.is_relative_to(Path.home()/'.agents'):
            raise ValueError("redirected destination: " + link)
        if dest.is_symlink() and dest.resolve() == target:
            continue
        if dest.is_symlink() or dest.exists():
            raise ValueError("preserved conflicting skill: " + link)
        pending.append((dest, os.path.relpath(target, dest.parent)))
    if check and pending:
        raise ValueError(f"{len(pending)} missing links")
    made = []
    if not dry_run and not check:
        try:
            for dest, target in pending:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.symlink_to(target, target_is_directory=True)
                made.append((dest, target))
        except OSError:
            for dest, target in reversed(made):
                if dest.is_symlink() and os.readlink(dest) == target:
                    dest.unlink()
            raise
    return dict(counts, roles=len(roles), missing_before=len(pending), created=len(made))
