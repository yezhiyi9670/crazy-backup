import importlib.util
import os
import importlib
from pathlib import Path
import sys
from typing import TypedDict

from checker import get_out_of_repo_dests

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
    
    for item in api.declared_items():
        dests.add(item['dst'])
        groups.add(item['group'])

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
        'groups': list(groups),
    }
