import argparse
from contextvars import ContextVar
import fnmatch
import os
import subprocess
import sys
import traceback
import json
from typing import Any, Literal, Optional, Set, Tuple, TypedDict, Union
from pathlib import Path

import ruyaml

from api import API, BackupItem, ResolvedBackupOptions, _DEFAULT_RESOLVED_OPTIONS
import checker
import lists_importer
import utils
from virtual_remote import handle_virtual_item, is_virtual_path, virtual_check_exists, virtual_check_path_type, virtual_resolve_path, c_AllInfo
from utils import create_named_temp_yml, json_display, yaml_metadata_dump

class MetadataUpdateItem(TypedDict):
    d_metadata_update: Literal[True]
    src: str
    dst: str
    repo: str

def filter_by_wildcards(items: list[str], filter: list[str]):
    if len(filter) == 0:
        return items
    ret: list[str] = []
    for item in items:
        if any(map(lambda pattern: fnmatch.fnmatch(item, pattern), filter)):
            ret.append(item)
    return ret

def list_dsl_with_filter(filter: list[str]):
    files = lists_importer.list_files()
    return filter_by_wildcards(files, filter)

def cmd_show(args: argparse.Namespace):
    files = list_dsl_with_filter(args.files)
    collective_repos = set()
    collective_groups = set()
    for file in files:
        print(f'======== {file} ========')
        api = API()
        try:
            lists_importer.enroll(api, [ file ])
        except:
            print(f'{file}: Enrollment failed due to exception.', file=sys.stderr)
            traceback.print_exc()
            print()
            continue
        print('repos:')
        for repo in api.declared_repos():
            collective_repos.add(repo)
            print('  -', json_display(repo))
        print('items:')
        for item in api.declared_items():
            print('  - src:', json_display(item['src']))
            if API.format_location(item['src']) != resolve_path(item['src']):
                print('    src_resolves_to:', json_display(resolve_path(item['src'])))
            print('    dst:', json_display(item['dst']))
            if API.format_location(item['dst']) != resolve_path(item['dst']):
                print('    dst_resolves_to:', json_display(resolve_path(item['dst'])))
            print('    options:', json_display(dict(item['options'])))
            collective_groups.add(item['group'])
            if item['group'] != file:
                print('    group:', json_display(item['group']))
        print()
    print('======== [collective info] ========')
    print('repos:')
    for repo in collective_repos:
        print('  -', json_display(repo))
    print('groups:')
    for group in collective_groups:
        print('  -', json_display(group))
    print()
    print(
        'Note: Be aware that while executing any actual logic,' "\n"
        '      all DSL files will be enrolled in one go, not one at a time on demand.' "\n"
        '      Any enrollment error will prevent execution of every action.',
        file=sys.stderr
    )
    return 0

def cmd_ls(args: argparse.Namespace):
    filter = args.groups
    all_info = lists_importer.enroll_and_get_all()
    filtered_groups = filter_by_wildcards(all_info['groups'], filter)
    for group in filtered_groups:
        print(group)

def rclone_check_exists(path: str):
    '''
    Check whether a possibly-remote path exists by invoking rclone.
    '''
    if not API.is_remote_path(path):
        return os.path.exists(path)
    if is_virtual_path(path):
        return virtual_check_exists(path)
    proc = subprocess.run([
        'rclone', 'lsf', path
    ], capture_output=True)
    return proc.returncode == 0

def resolve_path(path: str):
    if is_virtual_path(path):
        return virtual_resolve_path(path)
    return API.resolve_location(path)

def rclone_check_path_type(resolved_path: str) -> Union[Literal['file'], Literal['dir'], Literal['none'], Literal['virtual']]:
    if not API.is_remote_path(resolved_path):
        if not os.path.exists(resolved_path):
            return "none"
        if os.path.isdir(resolved_path):
            return "dir"
        return "file"
    if is_virtual_path(resolved_path):
        return virtual_check_path_type(resolved_path)
    
    cmd = ["rclone", "lsjson", "--stat", "--no-modtime", "--no-mimetype", resolved_path]
    
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)

    if result.returncode != 0:
        return "none"

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return "none"

    if data.get("IsDir") is True:
        return "dir"
    else:
        return "file"

def cmd_run(args: argparse.Namespace):
    all_info = lists_importer.enroll_and_get_all()
    t_AllInfo = c_AllInfo.set(all_info)
    try:
        cmd_run_inner(args)
    finally:
        c_AllInfo.reset(t_AllInfo)

def cmd_run_inner(args: argparse.Namespace):
    if args.yes and args.no:
        print('Error: Yes or no?', file=sys.stderr)
        return 1

    filter = args.groups
    all_info = c_AllInfo.get()
    assert all_info is not None, 'Expected c_AllInfo context to be provided.'
    filtered_groups = filter_by_wildcards(all_info['groups'], filter)
    if len(filtered_groups) == 0:
        print('Error: No group filtered. Aborting.', file=sys.stderr)
        print('       (help: run `program/main.py ls` for a list of available groups)', file=sys.stderr)
        return 4

    group_to_total: dict[Optional[str], int] = {}
    for item in all_info['items']:
        group_to_total.setdefault(item['group'], 0)
        group_to_total[item['group']] += 1
    
    if args.pick_groups:
        print('#==> List of filtered groups:', file=sys.stderr)
        print('filtered_groups:', file=sys.stderr)
        for i, group in enumerate(filtered_groups):
            print(f'  {i+1}: [{json_display(group)}, {group_to_total[group]}]', file=sys.stderr)
        print(file=sys.stderr)
        filtered_groups = utils.pick_items(filtered_groups, '#[?] Pick groups (e.g. 1,3-5,9): ', '#[!] ')
        print(file=sys.stderr)
        if len(filtered_groups) == 0:
            print('Error: Nothing selected. Aborting', file=sys.stderr)
            return 4

    print('#==> Performing existence checks. Nothing will be changed in this stage.')

    print('repo_existence_checks:')
    existent_repos: list[str] = []
    for repo in all_info['repos']:
        if is_virtual_path(repo):
            check_result = False
        else:
            check_result = rclone_check_exists(repo)
        if check_result:
            existent_repos.append(repo)
        print(f'  {json_display(repo)}: {"true" if check_result else "false"}')
    unavailable_dests = checker.get_out_of_repo_dests(all_info['dests'], existent_repos)

    print('src_existence_checks:')
    src_to_existence: dict[str, bool] = {}
    for item in all_info['items']:
        if item['group'] not in filtered_groups:
            continue
        src = item['src']
        if src in src_to_existence:
            continue
        if not args.save_metadata_only:
            check_result = rclone_check_exists(src)
        else:
            check_result = True
        src_to_existence[src] = check_result
        if not args.save_metadata_only:
            print(f'  {json_display(src)}: {"true" if check_result else "false"}')
        else:
            print(f'  {json_display(src)}: "skipped"')

    availables: list[BackupItem] = []
    group_to_available: dict[Optional[str], int] = {}
    for item in all_info['items']:
        if item['group'] not in filtered_groups:
            continue
        group_to_available.setdefault(item['group'], 0)
        if not src_to_existence.get(item['src'], False):
            continue
        if item['dst'] in unavailable_dests:
            continue
        group_to_available[item['group']] += 1
        availables.append(item)

    print()
    print('#==> Summary of all checked groups:')
    groupsum_total = 0
    groupsum_available = 0
    print('group_stats:')
    for group in filtered_groups:
        print('  - group:', json_display(group))
        print('    count:', json_display({
            'available': group_to_available[group],
            'total': group_to_total[group],
        }))
        groupsum_available += group_to_available[group]
        groupsum_total += group_to_total[group]
    print('sum:', json_display({
        'available': groupsum_available,
        'total': groupsum_total,
    }))
    print()

    if len(availables) == 0:
        print('#==> Nothing to do.', file=sys.stderr)
        return 4
    if args.no:
        print('#==> Stopping due to `--no` argument.', file=sys.stderr)
        return 2
    
    if not args.yes and not args.simulate:
        if utils.yes_no(f'#[?] Proceed {len(availables)} candidates? [y/n]: ', None, '#[!] Invalid response.'):
            print(file=sys.stderr)
        else:
            print(file=sys.stderr)
            return 2
    
    print('#==> Performing actual actions.')
    touched_repos = checker.get_repos_touched_by_items(existent_repos, availables)
    print('touched_repos:')
    for repo in touched_repos:
        print('  -', json_display(repo))
    print()
    repo_to_update: dict[str, MetadataUpdateItem] = {}
    meaningful_paths = checker.get_dest_in_repo_meaningful_paths(touched_repos, all_info)
    dest_set = set(map(Path, all_info['dests']))
    for repo in touched_repos:
        if args.simulate:
            tmp_path = '/tmp/fakepath.yml'
        else:
            mapping, strays = checker.get_repo_mapping_and_strays(repo, all_info, dest_set, meaningful_paths)
            repo_metadata = {
                'mapping': mapping,
                'strays': strays,
            }
            tmp_file, tmp_path = create_named_temp_yml()
            yaml_metadata_dump(repo_metadata, tmp_file)
        repo_to_update[repo] = {
            'd_metadata_update': True,
            'src': tmp_path,
            'dst': os.path.abspath(repo + '/' + checker.BACKUP_METADATA_FILE_NAME),
            'repo': repo
        }

    while True:
        success = 0
        fail = 0
        failed_backup_items: list[BackupItem] = []
        failed_metadata_items: list[MetadataUpdateItem] = []
        if args.simulate:
            print('would_run:')
        joint_tasks: list[Union[BackupItem, MetadataUpdateItem]] = [
            *(availables if not args.save_metadata_only else []),
            *map(lambda r: repo_to_update[r], touched_repos)
        ]
        for i, item in enumerate(joint_tasks):
            if 'd_metadata_update' not in item:
                # Backup
                if not args.simulate:
                    print(f'================ {i+1}/{len(joint_tasks)} (backup) ================', file=sys.stderr)
                src_resolved = resolve_path(item['src'])
                dst_resolved = resolve_path(item['dst'])
                src_type = rclone_check_path_type(src_resolved)
                options = item['options']
                if handle_item(src_resolved, dst_resolved, src_type, options, args.simulate):
                    success += 1
                else:
                    fail += 1
                    failed_backup_items.append(item)
                if not args.simulate:
                    print(file=sys.stderr)
            else:
                # Metadata
                src_resolved = resolve_path(item['src'])
                dst_resolved = resolve_path(item['dst'])
                if args.simulate:
                    print('  - action: "update_metadata"')
                    print('    dst_resolves_to:', json_display(dst_resolved))
                    success += 1
                else:
                    print(f'================ {i+1}/{len(joint_tasks)} (metadata) ================', file=sys.stderr)
                    src_type = rclone_check_path_type(src_resolved)
                    options = _DEFAULT_RESOLVED_OPTIONS
                    if handle_item(src_resolved, dst_resolved, src_type, options, args.simulate):
                        success += 1
                    else:
                        fail += 1
                        failed_metadata_items.append(item)
                    print(file=sys.stderr)
                    

        print(f'================ Finish ================', file=sys.stderr)
        print('summary:')
        print(f'  total: {success + fail}')
        print(f'  success: {success}')
        if fail > 0:
            print(f'  failure: {fail}')
        if fail > 0:
            print('failed_items:')
            for item in failed_backup_items:
                print('  - src:', json_display(item['src']))
                if API.format_location(item['src']) != resolve_path(item['src']):
                    print('    src_resolves_to:', json_display(resolve_path(item['src'])))
                print('    dst:', json_display(item['dst']))
                if API.format_location(item['dst']) != resolve_path(item['dst']):
                    print('    dst_resolves_to:', json_display(resolve_path(item['dst'])))
                print('    options:', json_display(dict(item['options'])))
                print('    group:', json_display(item['group']))
            for item in failed_metadata_items:
                print('  - action: "update_metadata"')
                print('    dst:', json_display(item['dst']))
                if API.format_location(item['dst']) != resolve_path(item['dst']):
                    print('    dst_resolves_to:', json_display(resolve_path(item['dst'])))
            print()
            if args.ask_retry and utils.yes_no('#[?] Retry failed items? [y/n]: ', None, '#[!] Invalid response'):
                availables = failed_backup_items
                touched_repos_by_failed_backups = checker.get_repos_touched_by_items(existent_repos, failed_backup_items)
                touched_repos_by_failed_metadata = [ item['repo'] for item in failed_metadata_items ]
                touched_repos = [
                    repo
                    for repo in existent_repos
                    if repo in touched_repos_by_failed_backups or repo in touched_repos_by_failed_metadata
                ]
                print(file=sys.stderr)
            else:
                print(file=sys.stderr)
                return 1000 + fail
        else:
            break
    
    print()
    return 0

def handle_item(
    src_resolved: str, dst_resolved: str,
    src_type: Union[Literal['file'], Literal['dir'], Literal['virtual'], Literal['none']],
    options: ResolvedBackupOptions,
    simulate: bool
):
    if not simulate:
        print(f'[Resolved src]: {src_resolved}', file=sys.stderr)
        print(f'[Resolved dst]: {dst_resolved}', file=sys.stderr)
    if src_type == 'none':
        if simulate:
            print('  - error: "src_type_check_failed"')
            print('    src_resolves_to:', json_display(src_resolved))
        else:
            print('[Verdict]: Failure', file=sys.stderr)
            print('[Reason]: Failed to check src type', file=sys.stderr)
        return False
    elif src_type == 'virtual':
        return handle_virtual_item(src_resolved, dst_resolved, src_type, options, simulate)
    else:
        return handle_normal_rclone_item(src_resolved, dst_resolved, src_type, options, simulate)

def handle_normal_rclone_item(
    src_resolved: str, dst_resolved: str,
    src_type: Union[Literal['file'], Literal['dir']],
    options: ResolvedBackupOptions,
    simulate: bool
):
    dir_option_args = API.rclone_option_args(options)
    dir_option_args += [ '--delete-during', '--multi-thread-streams=6', '--progress' ]
    file_option_args = [ '--multi-thread-streams=6', '--progress' ]
    if simulate:
        print('  - [')
        print(f"      'rclone', '{ 'sync' if src_type == 'dir' else 'copyto' }',")
        print(f"      {''.join([
            json_display(arg) + ', '
            for arg in (dir_option_args if src_type == 'dir' else file_option_args)
        ])}")
        print(f"      {json_display(src_resolved)},")
        print(f"      {json_display(dst_resolved)}")
        print('    ]')
        return True
    else:
        rclone_cmd = [
            'rclone',
            ('sync' if src_type == 'dir' else 'copyto'),
            *(dir_option_args if src_type == 'dir' else file_option_args),
            src_resolved, dst_resolved
        ]
        proc = subprocess.run(rclone_cmd, stdout=sys.stderr, stderr=sys.stderr)
        if proc.returncode == 0:
            print('[Verdict]: Success', file=sys.stderr)
            return True
        else:
            print('[Verdict]: Failure', file=sys.stderr)
            print(f'[Return code]: {proc.returncode}', file=sys.stderr)
            return False

def cmd_repocheck(args: argparse.Namespace):
    all_info = lists_importer.enroll_and_get_all()
    filtered_repos = filter_by_wildcards(all_info['repos'], args.repos)

    print('repo_existence_checks:')
    existent_repos: list[str] = []
    for repo in filtered_repos:
        if API.is_remote_path(repo):
            continue
        check_result = os.path.exists(repo)
        if check_result:
            existent_repos.append(repo)
        print(f'  {json_display(repo)}: {"true" if check_result else "false"}')
    print()

    # FIXME: This whole thing can still be vastly optimized, but not needed for now.
    
    meaningful_paths = checker.get_dest_in_repo_meaningful_paths(existent_repos, all_info)
    dest_set = set(map(Path, all_info['dests']))

    print('repo_to_stray_inodes:')
    for repo in existent_repos:
        _, strays = checker.get_repo_mapping_and_strays(repo, all_info, dest_set, meaningful_paths)
        if len(strays) > 0:
            print(f'  {json_display(repo)}:')
            for stray in strays:
                print(f'    - {json_display(stray)}')
    
    return 0

def main():
    parser = argparse.ArgumentParser(
        prog="program/main.py",
        description="Perform incremental latest-only backup based on paths defined in list.d.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    sub = subparsers.add_parser(
        "show",
        help="Show the list of DSL files we have and their declaration results (for debugging).",
    )
    sub.set_defaults(func=cmd_show)
    sub.add_argument(
        "files",
        nargs='*',
        help="The DSL file names to show. Supports wildcard."
    )

    sub = subparsers.add_parser(
        "ls",
        help="Show available backup groups.",
    )
    sub.set_defaults(func=cmd_ls)
    sub.add_argument(
        "groups",
        nargs='*',
        help="Filter groups. Supports wildcard."
    )

    sub = subparsers.add_parser(
        "run",
        help="Run backup pipeline.",
    )
    sub.set_defaults(func=cmd_run)
    sub.add_argument(
        "--no", "-n",
        action='store_true',
        help="Do not execute. Do not even dry run."
    )
    sub.add_argument(
        "--yes", "-y",
        action='store_true',
        help="Skip confirmation before actual execution."
    )
    sub.add_argument(
        "--pick-groups", "-p",
        action='store_true',
        help="Interactively pick groups before checking anything."
    )
    sub.add_argument(
        "--ask-retry", "-r",
        action='store_true',
        help="Prompt whether to retry when some items are unsuccessful."
    )
    sub.add_argument(
        "--simulate", "--dry-run", "-s",
        action='store_true',
        help="In actual execution phase, show what commands are about to be executed without executing."
    )
    sub.add_argument(
        "--save-metadata-only", "-m",
        action='store_true',
        help="Skip all source existence checks. Assume all backup items have been successful and update metadata."
    )
    sub.add_argument(
        "groups",
        nargs='*',
        help="Filter groups. Supports wildcard."
    )

    sub = subparsers.add_parser(
        "repocheck",
        help="Check repo directories for any stray non-destination folders in them. Supports only non-remote repos.",
    )
    sub.set_defaults(func=cmd_repocheck)
    sub.add_argument(
        "repos",
        nargs='*',
        help="Filter repos by absolute path. Supports wildcard."
    )

    args = parser.parse_args()
    return args.func(args)

if __name__ == '__main__':
    SystemExit(main())
