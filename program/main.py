import argparse
import fnmatch
import traceback
import json
from typing import Any

from api import API
import lists_importer

def list_dsl_with_filter(filter: list[str]):
    files = lists_importer.list_files()
    if len(filter) == 0:
        return files
    ret: list[str] = []
    for file in files:
        if any(map(lambda pattern: fnmatch.fnmatch(file, pattern), filter)):
            ret.append(file)
    return ret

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
            print('    dst:', json_display(item['dst']))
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

    args = parser.parse_args()
    return args.func(args)

if __name__ == '__main__':
    SystemExit(main())
