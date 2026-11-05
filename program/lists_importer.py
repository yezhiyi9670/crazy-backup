import importlib.util
import os
import importlib
from pathlib import Path
import sys

DSL_FOLDER = os.path.join(os.path.dirname(__file__), '..', 'list.d')
DSL_SUFFIX = '.list.py'
DSL_CALLABLE_NAME = 'enroll'

from api import API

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
