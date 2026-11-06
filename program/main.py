import argparse
import fnmatch
import os
import traceback
import json
from typing import Any

from api import API
import lists_importer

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

def json_display(object: Any):
    return json.dumps(object, ensure_ascii=False)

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
            print('Enrollment failed due to exception.')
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
            if API.format_location(item['src']) != API.resolve_location(item['src']):
                print('    src_resolves_to:', json_display(API.resolve_location(item['src'])))
            print('    dst:', json_display(item['dst']))
            if API.format_location(item['dst']) != API.resolve_location(item['dst']):
                print('    dst_resolves_to:', json_display(API.resolve_location(item['dst'])))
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
        '      Any enrollment error will prevent execution of every action.'
    )
    return 0

def cmd_ls(args: argparse.Namespace):
    filter = args.groups
    all_info = lists_importer.enroll_and_get_all()
    filtered_groups = filter_by_wildcards(all_info['groups'], filter)
    for group in filtered_groups:
        print(group)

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

    args = parser.parse_args()
    return args.func(args)

if __name__ == '__main__':
    SystemExit(main())
