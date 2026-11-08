import atexit
from io import StringIO
import json
import os
import sys
import tempfile
from typing import Literal, TypeVar, Union, Any

import ruyaml


T = TypeVar('T')

def json_display(object: Any):
    return json.dumps(object, ensure_ascii=False)

def yaml_metadata_dump(object: Any, stream: Any):
    yaml = ruyaml.YAML()
    yaml.width = 10240
    yaml.dump(object, stream)

def pick_items(items: list[T], prompt='', error_prefix='') -> list[T]:
    '''
    Ask the user to pick items for a list by typing numbers or number ranges.

    The numberings are 1-indexed.
    '''
    picked_items = set()
    while True:
        try:
            picked_items = set()
            pick_spec = input(prompt)
            pick_specs = [ s.strip() for s in pick_spec.replace(';', ',').split(',') if s.strip() != '' ]
            for spec in pick_specs:
                def parseint_safe(s: str):
                    if s == '':
                        return -1
                    try:
                        return int(s)
                    except ValueError:
                        return '?'
                segments = [ parseint_safe(s) for s in spec.replace('–', '-').split('-') ]
                if len(segments) not in [1, 2] or '?' in segments:
                    raise ValueError(f'Number or number range not understood: {spec}')
                if len(segments) == 1:
                    num = segments[0]
                    assert isinstance(num, int)
                    if num <= 0 or num > len(items):
                        raise ValueError(f'Number out of range: {num}')
                    picked_items.add(items[num-1])
                if len(segments) == 2:
                    assert isinstance(segments[0], int) and isinstance(segments[1], int)
                    if segments[0] != -1 and segments[1] != -1 and not (segments[0] <= segments[1]):
                        raise ValueError(f'Reversed range: {spec}')
                    begin = 1 if segments[0] == -1 else max(segments[0], 1)
                    end = len(items) if segments[1] == -1 else min(segments[1], len(items))
                    for num in range(begin, end + 1, 1):
                        picked_items.add(items[num-1])
            break
        except ValueError as err:
            print(error_prefix + str(err), file=sys.stderr)
        except EOFError:
            break
    return [ item for item in items if item in picked_items ]

def yes_no(prompt='', default: Union[Literal[True], Literal[False], None] = None, error_text=''):
    while True:
        try:
            response = input(prompt)
        except EOFError:
            return default if default is not None else False
        if response[0:1].lower() == 'y':
            return True
        elif response[0:1].lower() == 'n':
            return False
        elif response.rstrip() == '' and default is not None:
            return default
        else:
            print(error_text, file=sys.stderr)

def create_named_temp_yml():
    tmp_file = tempfile.NamedTemporaryFile(mode='w+', delete=False, suffix='.yml')
    tmp_path = tmp_file.name
    atexit.register(os.unlink, tmp_path)
    return tmp_file, tmp_path
