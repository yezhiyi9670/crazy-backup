from contextvars import ContextVar
import importlib.util
import os
import importlib
from pathlib import Path
import sys
from typing import Any, TypedDict

from ruyaml import Optional

from checker import get_in_dest_dests, get_in_dest_repos, get_in_repo_repos, get_out_of_repo_dests, get_toolkit_containing_repos

DSL_FOLDER = os.path.join(os.path.dirname(__file__), '..', 'list.d')
DSL_SUFFIX = '.list.py'
DSL_CALLABLE_NAME = 'enroll'

from api import API, BackupItem

def list_files():
    '''
    Return list of seemingly valid DSL files in DSL_FOLER.
    Only basename, not absolute path.
    '''
    ret: list[str] = []
    for item in os.listdir(DSL_FOLDER):
        if not item.endswith(DSL_SUFFIX):
            continue
        ret.append(item)
    return ret

def enroll(api: API, files: list[str]):
    '''
    Enroll lists to the provided API.
    Arg `files` could contain relative path (relative to pre-defined DSL_FOLDER or absolute path).
    '''
    for file in files:
        path = Path(os.path.join(DSL_FOLDER, file))
        module_name = file[:-len(DSL_SUFFIX)]
        spec = importlib.util.spec_from_file_location(
            name=module_name, location=path,
            submodule_search_locations=[str(path.parent)],
        )
        if spec is None or spec.loader is None:
            raise ImportError(f'Could not load a module from "{file}".')
        module = importlib.util.module_from_spec(spec)

        sys.modules[module_name] = module  # Some module may expect to look up themselves
        try:
            spec.loader.exec_module(module)
            dsl_callable = getattr(module, DSL_CALLABLE_NAME, None)
            if callable(dsl_callable):
                with api.config(group=file):
                    dsl_callable(api)
            else:
                raise ImportError(
                    f'Expected "{file}" to export "{DSL_CALLABLE_NAME}".'
                )
        except Exception:
            raise
        finally:
            sys.modules.pop(module_name, None)

class AllInfo(TypedDict):
    items: list[BackupItem]
    dests: list[str]
    repos: list[str]
    groups: list[str]

def enroll_and_get_all() -> AllInfo:
    files = list_files()
    api = API()
    enroll(api, files)
    
    dests = set()
    groups = set()
    group_list: list[Any] = []  # Preserves order
    
    for item in api.declared_items():
        dests.add(item['dst'])
        if item['group'] not in groups:
            group_list.append(item['group'])
            groups.add(item['group'])

    in_dest_repos = get_in_dest_repos(list(dests), api.declared_repos())
    if len(in_dest_repos) > 0:
        print(
            'FATAL: The following backup repos are inside at least one of the destinations.' "\n"
            '       This is prohibited since data overwriting tug war could happen.',
            file=sys.stderr
        )
        for repo in in_dest_repos:
            print('       -', repo, file=sys.stderr)
        print(file=sys.stderr)
        raise ValueError('Fatal misconfiguration: In-destination repos found. See previous logs for more info.')

    toolkit_containing_repos = get_toolkit_containing_repos(list(dests), api.declared_repos())
    if len(toolkit_containing_repos) > 0:
        print(
            'FATAL: The following backup repos contains the toolkit itself.' "\n"
            '       This may result in overwriting.',
            file=sys.stderr
        )
        for repo in toolkit_containing_repos:
            print('       -', repo, file=sys.stderr)
        print(
            '       (help: DO NOT run the backed-up copy of the backup tool. Copy it elsewhere or run the original one)',
            file=sys.stderr
        )
        print(file=sys.stderr)
        raise ValueError('Fatal misconfiguration: Attempted to run inside a backup repo. See previous logs for more info.')

    in_dest_dests = get_in_dest_dests(list(dests), api.declared_repos())
    if len(in_dest_dests) > 0:
        print(
            'FATAL: The following destinations are inside other destinations.' "\n"
            '       This is prohibited since data overwriting tug war could happen.',
            file=sys.stderr
        )
        for dest in in_dest_dests:
            print('       -', dest, file=sys.stderr)
        print(file=sys.stderr)
        raise ValueError('Fatal misconfiguration: In-destination destinations found. See previous logs for more info.')

    in_repo_repos = get_in_repo_repos(list(dests), api.declared_repos())
    if len(in_repo_repos) > 0:
        print(
            'WARNING: The following backup repos are inside other repos.' "\n"
            '         This works, but probably signals misconfiguration.',
            file=sys.stderr
        )
        for repo in in_repo_repos:
            print('         -', repo, file=sys.stderr)
        print(file=sys.stderr)
        
    out_of_repo_dests = get_out_of_repo_dests(list(dests), api.declared_repos())
    if len(out_of_repo_dests) > 0:
        print(
            'WARNING: The following destinations are out of any backup repo.' "\n"
            '         These items will always be considered unavailable.',
            file=sys.stderr
        )
        for dest in out_of_repo_dests:
            print('         -', dest, file=sys.stderr)
        print(
            '         (help: if you mean to backup to those paths, use `api.repo()` to declare repos that contain them)',
            file=sys.stderr
        )
        print(file=sys.stderr)
    return {
        'items': api.declared_items(),
        'repos': api.declared_repos(),
        'dests': list(dests),
        'groups': group_list,
    }
