from contextvars import ContextVar
import os
import sys
from typing import Literal, Optional, Union
import ruyaml
import tempfile
import atexit

from api import ResolvedBackupOptions
from lists_importer import AllInfo
from prompt import json_display

'''
A context var consumed by this module.
Caller need to provide this in any actual-run scenarios, but does not need to provide
it in dry-run or debugging scenarios.
'''
c_AllInfo: ContextVar[Optional[AllInfo]] = ContextVar('c_AllInfo', default=None)

VIRTUAL_PREFIX = 'This:'

def is_virtual_path(path: str):
    return path.startswith(VIRTUAL_PREFIX)

def virtual_check_exists(path: str):
    return path in [
        f'{VIRTUAL_PREFIX}/Self',
        f'{VIRTUAL_PREFIX}/List'
    ]

def virtual_resolve_path(path: str):
    if path == f'{VIRTUAL_PREFIX}/Self':
        return os.path.join(os.path.dirname(__file__), '..')
    if path == f'{VIRTUAL_PREFIX}/List':
        list_context = c_AllInfo.get()
        if list_context is None:
            return '/tmp/fakepath.yml'
        tmp_file = tempfile.NamedTemporaryFile(mode='w+', delete=False, suffix='.yml')
        tmp_path = tmp_file.name
        atexit.register(os.unlink, tmp_path)
        ruyaml.YAML().dump(list_context, tmp_file)
        return tmp_path
    return path

def virtual_check_path_type(resolved_path: str) -> Union[Literal['file'], Literal['dir'], Literal['none'], Literal['virtual']]:
    if resolved_path == f'{VIRTUAL_PREFIX}/List':
        return 'virtual'
    return 'none'

def handle_virtual_item(
    src_resolved: str, dst_resolved: str,
    src_type: Literal['virtual'],
    options: ResolvedBackupOptions,
    simulate: bool
):
    if simulate:
        print('  - error: "src_virtual_path_not_supported"')
        print('    src_resolves_to:', json_display(src_resolved))
    else:
        print('[Verdict]: Failure', file=sys.stderr)
        print('[Reason]: Source virtual path not supported', file=sys.stderr)
    return False
