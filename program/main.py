import argparse
from contextvars import ContextVar
import fnmatch
import os
import subprocess
import sys
import traceback
import json
from typing import Any, Literal, Optional, Union
from pathlib import Path

from api import API, BackupItem, ResolvedBackupOptions
import checker
import lists_importer
import prompt
from virtual_remote import handle_virtual_item, is_virtual_path, virtual_check_exists, virtual_check_path_type, virtual_resolve_path, c_AllInfo
from prompt import json_display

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
        filtered_groups = prompt.pick_items(filtered_groups, '#[?] Pick groups (e.g. 1,3-5,9): ', '#[!] ')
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
        check_result = rclone_check_exists(src)
        src_to_existence[src] = check_result
        print(f'  {json_display(src)}: {"true" if check_result else "false"}')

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
    print('group_stats:')
    for group in filtered_groups:
        print('  - group:', json_display(group))
        print('    count:', json_display({
            'available': group_to_available[group],
            'total': group_to_total[group],
        }))
    print()

    if len(availables) == 0:
        print('#==> Nothing to do.', file=sys.stderr)
        return 4
    if args.no:
        print('#==> Stopping due to `--no` argument.', file=sys.stderr)
        return 2
    
    if not args.yes and not args.simulate:
        if prompt.yes_no(f'#[?] Proceed {len(availables)} candidates? [y/n]: ', None, '#[!] Invalid response.'):
            print(file=sys.stderr)
        else:
            print(file=sys.stderr)
            return 2
    
    print('#==> Performing actual actions.')
    while True:
        success = 0
        fail = 0
        failed_items: list[BackupItem] = []
        if args.simulate:
            print('would_run:')
        for i, item in enumerate(availables):
            if not args.simulate:
                print(f'================ {i+1}/{len(availables)} ================', file=sys.stderr)
            src_resolved = resolve_path(item['src'])
            dst_resolved = resolve_path(item['dst'])
            src_type = rclone_check_path_type(src_resolved)
            options = item['options']
            if handle_item(src_resolved, dst_resolved, src_type, options, args.simulate):
                success += 1
            else:
                fail += 1
            if not args.simulate:
                print(file=sys.stderr)

        print(f'================ Finish ================', file=sys.stderr)
        print('summary:')
        print(f'  total: {success + fail}')
        print(f'  success: {success}')
        if fail > 0:
            print(f'  failure: {fail}')
        if fail > 0:
            print('failed_items:')
            for item in failed_items:
                print('  - src:', json_display(item['src']))
                if API.format_location(item['src']) != resolve_path(item['src']):
                    print('    src_resolves_to:', json_display(resolve_path(item['src'])))
                print('    dst:', json_display(item['dst']))
                if API.format_location(item['dst']) != resolve_path(item['dst']):
                    print('    dst_resolves_to:', json_display(resolve_path(item['dst'])))
                print('    options:', json_display(dict(item['options'])))
                print('    group:', json_display(item['group']))
            print()
            if args.ask_retry and prompt.yes_no('#[?] Retry failed items? [y/n]: ', None, '#[!] Invalid response'):
                availables = failed_items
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
    dir_option_args += [ '--delete-during', '--progress' ]
    file_option_args = [ '--progress' ]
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
    
    repo_paths = list(map(Path, existent_repos))
    dest_paths = list(map(Path, all_info['dests']))
    repo_set = set(repo_paths)
    dest_set = set(dest_paths)

    # Trace all repo and dest paths back to the outermost possible repo
    meaningful_paths_set = set()
    for cd in repo_paths + dest_paths:
        junctions = set([cd, *cd.parents]).intersection(repo_set)
        if len(junctions) == 0:
            continue
        outermost = min(junctions, key=lambda p: len(p.parts))
        while True:
            if cd in meaningful_paths_set:
                break
            meaningful_paths_set.add(cd)
            if cd == outermost:
                break
            if cd == cd.parent:
                break
            cd = cd.parent

    def traverse(cd: Path, recv_strays: list[str], spec: str='.'):
        if cd not in meaningful_paths_set:
            if cd.name.startswith('.') and cd.is_file():
                # Ignore regular dotfiles (but not dotdirs)
                return
            # Collect this path as stray. No need to further traverse.
            recv_strays.append(spec + ('/' if cd.is_dir() else ''))
            return
        if not cd.is_dir():
            return
        if cd in dest_set:
            # Dest dirs are meant to be opaque.
            return
        for subdir in cd.iterdir():
            traverse(subdir, recv_strays, spec + '/' + subdir.name)

    print('repo_to_stray_inodes:')
    for repo in existent_repos:
        strays = []
        traverse(Path(repo), strays)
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
