import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'publication-guard.py'


class PublicationGuardTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='publication-guard-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.repo = self.root / 'checkout'
        self.remote = self.root / 'remote.git'
        self.environment = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        self.run_command(['git', 'init', '--bare', '--initial-branch=main', str(self.remote)], cwd=self.root)
        self.run_command(['git', 'init', '--initial-branch=main', str(self.repo)], cwd=self.root)
        for key, value in [
            ('user.name', 'Publication guard test'),
            ('user.email', 'test@example.invalid'),
            ('commit.gpgsign', 'false'),
            ('tag.gpgsign', 'false'),
            ('core.hooksPath', str(self.repo / '.git/hooks')),
        ]:
            self.git('config', key, value)
        self.write('README.md', '# Public documentation\n')
        self.write('app.py', 'value = 1\n')
        self.write('plans/old.json', '{"example": "historical fixture"}\n')
        self.commit('Initial fixture')
        self.legacy = self.head()
        self.git('rm', 'plans/old.json')
        self.commit('Remove historical fixture')
        self.git('remote', 'add', 'origin', str(self.remote))
        self.git('push', '-u', 'origin', 'main')
        self.base = self.head()
        self.guard('install')

    def run_command(self, args, *, cwd=None, data=None, check=True):
        result = subprocess.run(args, cwd=cwd or self.repo, env=self.environment,
                                input=data, text=True, capture_output=True)
        if check:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def git(self, *args, **kwargs):
        return self.run_command(['git', *args], **kwargs)

    def guard(self, *args, **kwargs):
        return self.run_command([sys.executable, str(SCRIPT), *args], **kwargs)

    def write(self, path, content, *, cwd=None):
        target = (cwd or self.repo) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    def commit(self, message, *, cwd=None):
        self.git('add', '-A', cwd=cwd)
        self.git('commit', '-m', message, cwd=cwd)

    def head(self):
        return self.git('rev-parse', 'HEAD').stdout.strip()

    def remote_head(self, ref='refs/heads/main'):
        return self.git('--git-dir', str(self.remote), 'rev-parse', ref).stdout.strip()

    def push(self, *refs):
        return self.git('push', 'origin', *(refs or ('main',)), check=False)

    def assert_blocked(self, result, path):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(path, result.stderr)
        self.assertEqual(self.remote_head(), self.base)

    def approve(self, path, *, revision='HEAD', cwd=None):
        self.guard('approve', '--commit', revision, '--reason', 'Explicit approval for this test fixture',
                   '--', path, cwd=cwd)

    def test_existing_public_docs_and_ordinary_code_edits_pass(self):
        self.write('README.md', '# Public documentation\nUpdated setup instructions.\n')
        self.write('app.py', '# The caller requires a positive value.\nvalue = 2\n')
        self.commit('Update public guidance and code')
        self.assertEqual(self.push().returncode, 0)
        self.assertEqual(self.remote_head(), self.head())

    def test_new_markdown_is_blocked_before_remote_changes(self):
        self.write('docs/new.md', '# New documentation\n')
        self.commit('Add documentation')
        self.assert_blocked(self.push(), 'docs/new.md')

    def test_added_then_deleted_document_is_still_blocked(self):
        self.write('docs/temporary.md', '# Working material\n')
        self.commit('Add working material')
        self.git('rm', 'docs/temporary.md')
        self.commit('Remove working material')
        self.assert_blocked(self.push(), 'docs/temporary.md')

    def test_explicit_approval_is_local_and_matches_exact_content(self):
        path = 'docs/approved guide.md'
        self.write(path, '# Approved guide\n')
        self.commit('Add approved guide')
        self.approve(path)
        ledger = self.repo / '.git/publication-approvals.json'
        self.assertEqual(ledger.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.git('status', '--porcelain').stdout, '')
        self.assertEqual(self.push().returncode, 0)
        self.assertEqual(self.remote_head(), self.head())

    def test_changing_content_after_approval_requires_another_approval(self):
        self.write('docs/new.md', '# First version\n')
        self.commit('Add first version')
        self.approve('docs/new.md')
        self.write('docs/new.md', '# Different version\n')
        self.commit('Change the new document')
        self.assert_blocked(self.push(), 'docs/new.md')

    def test_approving_final_version_does_not_approve_earlier_versions(self):
        self.write('docs/new.md', '# Earlier version\n')
        self.commit('Add earlier version')
        self.write('docs/new.md', '# Reviewed final version\n')
        self.commit('Revise document')
        self.approve('docs/new.md')
        self.assert_blocked(self.push(), 'docs/new.md')

    def test_other_document_formats_and_extensionless_readme_are_checked(self):
        for path in ['guide.MD', 'docs/guide.mdx', 'docs/guide.rst', 'docs/guide.txt', 'package/README']:
            self.write(path, 'New documentation\n')
        self.commit('Add multiple document formats')
        result = self.push()
        for path in ['guide.MD', 'docs/guide.mdx', 'docs/guide.rst', 'docs/guide.txt', 'package/README']:
            self.assert_blocked(result, path)

    def test_private_paths_are_checked_regardless_of_extension(self):
        self.write('docs/research/example.json', '{}\n')
        self.commit('Add private-path fixture')
        self.assert_blocked(self.push(), 'docs/research/example.json')

    def test_new_version_of_approved_private_material_is_blocked(self):
        path = 'plans/example.json'
        self.write(path, '{"version": 1}\n')
        self.commit('Add explicitly approved fixture')
        self.approve(path)
        self.assertEqual(self.push().returncode, 0)
        self.base = self.head()
        self.write(path, '{"version": 2}\n')
        self.commit('Change private-path fixture')
        self.assert_blocked(self.push(), path)

    def test_new_branch_does_not_require_approval_for_existing_public_docs(self):
        self.git('switch', '-c', 'feature')
        self.write('app.py', 'value = 3\n')
        self.commit('Change code')
        self.assertEqual(self.push('feature').returncode, 0)
        self.assertEqual(self.remote_head('refs/heads/feature'), self.head())

    def test_stale_remote_tracking_ref_cannot_hide_an_unpublished_commit(self):
        self.write('docs/unpublished.md', '# Unpublished\n')
        self.commit('Add unpublished documentation')
        self.git('update-ref', 'refs/remotes/origin/stale', self.head())
        self.assert_blocked(self.push(), 'docs/unpublished.md')

    def test_every_ref_in_a_multi_branch_push_is_checked(self):
        self.git('switch', '-c', 'documents')
        self.write('docs/other-branch.md', '# New guide\n')
        self.commit('Add guide on another branch')
        self.git('switch', 'main')
        self.write('app.py', 'value = 4\n')
        self.commit('Change main')
        self.assert_blocked(self.push('main', 'documents'), 'docs/other-branch.md')
        self.assertEqual(self.git('ls-remote', 'origin', 'refs/heads/documents').stdout, '')

    def test_annotated_tag_cannot_publish_an_unreviewed_document(self):
        self.write('docs/tagged.md', '# Tagged guide\n')
        self.commit('Add guide')
        self.git('tag', '-a', 'review', '-m', 'Annotated test tag')
        self.assert_blocked(self.push('refs/tags/review'), 'docs/tagged.md')

    def test_merge_keeps_checks_for_files_deleted_on_the_merged_branch(self):
        self.git('switch', '-c', 'working-documents')
        self.write('docs/temporary.md', '# Temporary guide\n')
        self.commit('Add temporary guide')
        self.git('rm', 'docs/temporary.md')
        self.commit('Remove temporary guide')
        self.git('switch', 'main')
        self.git('merge', '--no-ff', 'working-documents', '-m', 'Merge fixture branch')
        self.assert_blocked(self.push(), 'docs/temporary.md')

    def test_tag_pointing_to_a_blob_fails_closed(self):
        blob = self.git('rev-parse', 'HEAD:README.md').stdout.strip()
        self.git('tag', 'blob-tag', blob)
        result = self.push('refs/tags/blob-tag')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git('ls-remote', 'origin', 'refs/tags/blob-tag').stdout, '')

    def test_remote_lookup_failure_blocks_publication(self):
        data = f'refs/heads/main {self.head()} refs/heads/main {self.base}\n'
        result = self.guard('check', 'missing', str(self.root / 'missing.git'), data=data, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('failed closed', result.stderr)

    def test_unknown_remote_base_requires_fetching_before_review(self):
        data = f'refs/heads/main {self.head()} refs/heads/main {"f" * 40}\n'
        result = self.guard('check', 'origin', str(self.remote), data=data, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Fetch the destination refs', result.stderr)

    def test_deletion_only_does_not_need_a_remote_lookup(self):
        data = f'(delete) {"0" * 40} refs/heads/old {self.base}\n'
        self.guard('check', 'missing', str(self.root / 'missing.git'), data=data)

    def test_old_private_tree_cannot_be_restored_as_a_new_branch(self):
        self.git('branch', 'old-tree', self.legacy)
        self.assert_blocked(self.push('old-tree'), 'plans/old.json')

    def test_approvals_and_installed_hook_work_in_linked_worktrees(self):
        worktree = self.root / 'linked'
        self.git('worktree', 'add', '-b', 'linked', str(worktree), 'main')
        self.write('docs/linked.md', '# Guide\n', cwd=worktree)
        self.commit('Add linked-worktree guide', cwd=worktree)
        self.assertNotEqual(self.git('push', 'origin', 'linked', cwd=worktree, check=False).returncode, 0)
        self.approve('docs/linked.md', cwd=worktree)
        self.git('push', 'origin', 'linked', cwd=worktree)
        ledger = json.loads((self.repo / '.git/publication-approvals.json').read_text())
        self.assertEqual(ledger['approvals'][0]['path'], 'docs/linked.md')

    def test_installer_preserves_an_existing_foreign_hook(self):
        hook = self.repo / '.git/hooks/pre-push'
        custom = '#!/bin/sh\necho existing-hook\n'
        hook.write_text(custom)
        result = self.guard('install', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(hook.read_text(), custom)

    def test_reinstall_preserves_local_approvals(self):
        self.approve('README.md')
        ledger = self.repo / '.git/publication-approvals.json'
        before = ledger.read_bytes()
        self.guard('install')
        self.assertEqual(ledger.read_bytes(), before)
        self.assertTrue(os.access(self.repo / '.git/hooks/pre-push', os.X_OK))

    def test_installer_refuses_to_write_into_a_custom_hooks_directory(self):
        custom = self.root / 'custom-hooks'
        self.git('config', 'core.hooksPath', str(custom))
        result = self.guard('install', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(custom.exists())

    def test_malformed_approval_data_blocks_instead_of_disabling_the_guard(self):
        (self.repo / '.git/publication-approvals.json').write_text('{invalid')
        self.write('app.py', 'value = 5\n')
        self.commit('Change code')
        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Invalid local approval file', result.stderr)

    def test_new_remote_checks_all_history_including_deleted_files(self):
        fresh = self.root / 'fresh.git'
        self.git('init', '--bare', str(fresh))
        result = self.git('push', str(fresh), 'main', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('plans/old.json', result.stderr)

    def test_approval_rejects_directories_and_patterns(self):
        result = self.guard('approve', '--reason', 'test', '--', '*', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.repo / '.git/publication-approvals.json').exists())


if __name__ == '__main__':
    unittest.main()
