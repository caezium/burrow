#!/usr/bin/env python3
"""Review new documentation and private work artifacts before Git publishes them."""

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile


DOC_SUFFIXES = {
    '.md', '.markdown', '.mdown', '.mdx', '.rst', '.adoc', '.asciidoc',
    '.txt', '.pdf', '.doc', '.docx', '.odt', '.rtf', '.ipynb',
}
DOC_NAMES = {'readme', 'changelog', 'contributing', 'license', 'copying', 'notice'}
PRIVATE_PREFIXES = (
    'plans/', 'research/', 'docs/research/', '.audit/', '.notes/',
    '.scratch/', '.claude/', '.codex/', 'agent-transcripts/',
)
HOOK = '''#!/bin/sh
# burrow-publication-guard
set -eu
common_dir="$(git rev-parse --path-format=absolute --git-common-dir)"
exec python3 "$common_dir/publication-guard.py" check "$@"
'''


class GuardError(Exception):
    pass


def git(*args, data=None):
    result = subprocess.run(['git', *args], input=data, capture_output=True)
    if result.returncode:
        raise GuardError(result.stderr.decode(errors='replace').strip())
    return result.stdout


def common_dir():
    return Path(os.fsdecode(git('rev-parse', '--path-format=absolute', '--git-common-dir')).strip())


def commit_id(revision):
    return git('rev-parse', '--verify', '--end-of-options', revision + '^{commit}').decode().strip()


def documentation(path):
    name = PurePosixPath(path.lower())
    return name.suffix in DOC_SUFFIXES or name.name in DOC_NAMES


def private_path(path):
    return path.lower().startswith(PRIVATE_PREFIXES)


def approval_file():
    return common_dir() / 'publication-approvals.json'


def read_approvals():
    path = approval_file()
    if not path.exists():
        return []
    try:
        document = json.loads(path.read_text())
        if document['version'] != 1 or not isinstance(document['approvals'], list):
            raise ValueError('unsupported format')
        for entry in document['approvals']:
            if not all(isinstance(entry.get(key), str) and entry[key] for key in ('path', 'blob', 'reason')):
                raise ValueError('invalid approval')
        return document['approvals']
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise GuardError(f'Invalid local approval file: {path}: {error}') from error


def atomic_write(path, contents, mode):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(contents)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def approve(args):
    """Record an explicit user decision, never an agent-inferred approval."""
    if not args.reason.strip():
        raise GuardError('Describe the explicit user approval in --reason.')
    revision = commit_id(args.commit)
    entries = read_approvals()
    for path in args.paths:
        rows = git('ls-tree', '-r', '-z', '--full-tree', revision, '--', path).split(b'\0')
        rows = [row for row in rows if row]
        if len(rows) != 1:
            raise GuardError(f'Expected one committed file, not a directory or pattern: {path!r}')
        metadata, actual_path = rows[0].split(b'\t', 1)
        _, kind, blob = metadata.decode().split()
        if os.fsdecode(actual_path) != path or kind != 'blob':
            raise GuardError(f'Expected an exact repository-relative file path: {path!r}')
        entries = [entry for entry in entries if (entry['path'], entry['blob']) != (path, blob)]
        entries.append({'path': path, 'blob': blob, 'reason': args.reason})
    payload = json.dumps({'version': 1, 'approvals': entries}, indent=2).encode() + b'\n'
    atomic_write(approval_file(), payload, 0o600)
    print(f'Recorded {len(args.paths)} exact-content approval(s) locally; nothing was published.')


def remote_commits(location):
    """Use advertised refs; stale local tracking refs must not exempt private commits."""
    refs = {}
    for line in git('ls-remote', '--heads', '--tags', '--', location).decode().splitlines():
        oid, ref = line.split()
        refs[ref] = oid
    tips = {refs.get(ref + '^{}', oid) for ref, oid in refs.items() if not ref.endswith('^{}')}
    if not tips:
        return set()
    result = git('cat-file', '--batch-check=%(objectname) %(objecttype)',
                 data=('\n'.join(sorted(tips)) + '\n').encode())
    return {line.split()[0] for line in result.decode().splitlines() if line.endswith(' commit')}


def changes(commit):
    parents = git('rev-list', '--parents', '-n', '1', commit).decode().split()[1:]
    revisions = [parents[0], commit] if parents else ['--root', commit]
    raw = git('diff-tree', '--no-commit-id', '--raw', '--no-abbrev', '-r', '-z', '--no-renames', *revisions)
    fields = raw.split(b'\0')
    for index in range(0, len(fields) - 1, 2):
        metadata = fields[index].decode().split()
        status = metadata[-1]
        if status != 'D':
            yield os.fsdecode(fields[index + 1]), metadata[3], status


def check(args):
    updates = []
    for line in sys.stdin:
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 4:
            raise GuardError('Malformed pre-push input; refusing to skip publication review.')
        _, local_oid, _, remote_oid = fields
        if set(local_oid) != {'0'}:
            updates.append((commit_id(local_oid), remote_oid))
    if not updates:
        return 0

    excluded = remote_commits(args.location)
    for _, old in updates:
        if set(old) != {'0'}:
            try:
                excluded.add(commit_id(old))
            except GuardError as error:
                raise GuardError('Fetch the destination refs and retry; the remote base is unavailable locally.') from error
    tips = sorted({commit for commit, _ in updates})
    revisions = git('rev-list', '--reverse', *tips, '--not', *sorted(excluded)).decode().splitlines()
    snapshots = [(commit, *change) for commit in revisions for change in changes(commit)]
    new_docs = {path for _, path, _, status in snapshots if status == 'A' and documentation(path)}
    candidates = [(commit, path, blob, 'private work path' if private_path(path) else 'new documentation')
                  for commit, path, blob, _ in snapshots if private_path(path) or path in new_docs]

    # A new branch can restore an already-published private tree without adding commits.
    for tip in tips:
        for row in git('ls-tree', '-r', '-z', tip).split(b'\0'):
            if row:
                metadata, path_bytes = row.split(b'\t', 1)
                path = os.fsdecode(path_bytes)
                if private_path(path):
                    candidates.append((tip, path, metadata.decode().split()[2], 'private work path'))

    approved = {(entry['path'], entry['blob']) for entry in read_approvals()}
    blocked = {}
    for commit, path, blob, reason in candidates:
        if (path, blob) not in approved:
            blocked.setdefault((path, blob), (commit, reason))
    if not blocked:
        print(f'Publication guard: checked {len(revisions)} outgoing commit(s).')
        return 0

    print('Publication review required; push blocked before uploading objects.', file=sys.stderr)
    for (path, blob), (commit, reason) in sorted(blocked.items()):
        print(f'  {commit[:12]} {path!r} ({reason}, blob {blob[:12]})', file=sys.stderr)
    print('Review every listed version. Only after explicit user approval, record each approved file with:', file=sys.stderr)
    print('  python3 scripts/publication-guard.py approve --commit <commit> --reason <user-approval> -- <path>', file=sys.stderr)
    print('Do not use --no-verify or invent an approval. Local approvals are not proof of a human decision.', file=sys.stderr)
    return 1


def install(_args):
    directory = common_dir()
    hook = Path(os.fsdecode(git('rev-parse', '--path-format=absolute', '--git-path', 'hooks/pre-push')).strip())
    if hook.parent.resolve() != (directory / 'hooks').resolve():
        raise GuardError('Custom hooks directory detected; integrate the publication check with that hook explicitly.')
    if hook.is_symlink() or (hook.exists() and hook.read_text() != HOOK):
        raise GuardError(f'Existing hook left untouched: {hook}. Integrate the publication check explicitly.')
    hook.parent.mkdir(parents=True, exist_ok=True)
    # Keep the checker available when switching to branches that predate this script.
    atomic_write(directory / 'publication-guard.py', Path(__file__).read_bytes(), 0o700)
    atomic_write(hook, HOOK.encode(), 0o755)
    print(f'Installed local pre-push check: {hook}')
    print('New clones need their own installation. Direct API writes do not run Git hooks.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    checker = commands.add_parser('check', help='Check Git pre-push updates supplied on stdin.')
    checker.add_argument('remote')
    checker.add_argument('location')
    checker.set_defaults(run=check)
    approval = commands.add_parser('approve', help='Record file contents explicitly approved by the user; never infer approval.')
    approval.add_argument('--commit', default='HEAD')
    approval.add_argument('--reason', required=True)
    approval.add_argument('paths', nargs='+')
    approval.set_defaults(run=approve)
    installer = commands.add_parser('install', help='Install the local pre-push hook without overwriting existing hooks.')
    installer.set_defaults(run=install)
    args = parser.parse_args()
    try:
        return args.run(args) or 0
    except (GuardError, OSError, ValueError) as error:
        print(f'Publication guard failed closed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
