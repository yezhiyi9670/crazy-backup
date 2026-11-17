from contextlib import contextmanager
from contextvars import ContextVar
import os
import re
from typing import (
    Generator,
    Literal,
    Optional,
    Sequence,
    TypeVar,
    TypedDict,
    Union,
    cast,
)
from typing_extensions import NotRequired, Unpack

T = TypeVar('T')
S = TypeVar('S')

# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

SymlinkHandling = Union[Literal['skip'], Literal['convert'], Literal['follow']]

class BackupOptions(TypedDict):
    """Partial options accepted from callers (merged over defaults)."""
    links: NotRequired[SymlinkHandling]
    exclude: NotRequired[list[str]]

class ResolvedBackupOptions(TypedDict):
    """Fully-populated options after merging with defaults."""
    links: SymlinkHandling
    exclude: list[str]

class ResolvedConfig(TypedDict):
    group: Optional[str]
    src: Optional[str]
    dst: Optional[str]
    options: ResolvedBackupOptions


# ---------------------------------------------------------------------------
# Keyword-argument bundles
# ---------------------------------------------------------------------------

class ConfigKwargs(TypedDict, total=False):
    """Keyword arguments for ``config()`` / ``bind()``."""
    group: Optional[str]
    src: Optional[str]
    dst: Optional[str]
    both: Optional[str]
    options: BackupOptions

class SrcCheckKwargs(TypedDict, total=False):
    """Keyword arguments for ``src_exists()`` (only src)."""
    src: Optional[str]

class DstCheckKwargs(TypedDict, total=False):
    """Keyword arguments for ``destination()`` (only dst)."""
    dst: Optional[str]

# ---------------------------------------------------------------------------
# Output shape
# ---------------------------------------------------------------------------

class BackupItem(TypedDict):
    group: Optional[str]
    src: str
    dst: str
    options: ResolvedBackupOptions

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

_EMPTY_OPTIONS: BackupOptions = {}

_DEFAULT_RESOLVED_OPTIONS: ResolvedBackupOptions = {
    'links': 'convert',
    'exclude': [ 'node_modules/', '__pycache__/', '.venv/', '.venv-*/', 'cargo_target/' ],
}

_DEFAULT_CONFIG: ResolvedConfig = {
    'group': None,
    'src': None,
    'dst': None,
    'options': _DEFAULT_RESOLVED_OPTIONS,
}


class API:
    def __init__(self) -> None:
        self.__repos: list[str] = [ ]
        self.__items: list[BackupItem] = [ ]
        self.__c_config: ContextVar[ResolvedConfig] = ContextVar(
            'API#__config',
            default=cast(
                ResolvedConfig,
                {
                    **_DEFAULT_CONFIG,
                    'options': _DEFAULT_RESOLVED_OPTIONS,
                },
            ),
        )

    @staticmethod
    def __merge_config(old: ResolvedConfig, new: ConfigKwargs) -> ResolvedConfig:
        def coalesce(a: Optional[T], b: S) -> Union[T, S]:
            return a if a is not None else b

        def join_path(base: Optional[str], rel: Optional[str], force_rel_syntax: bool) -> Optional[str]:
            if rel is None or rel == '':
                return base
            if base is None:
                return rel
            if force_rel_syntax and (rel == '!.' or rel.startswith('!./')):
                # Force relative-to-mounts.yml path.
                return rel[1:]
            if re.match(r'^([A-Za-z0-9\-_]+):$', rel):
                # Remote home-relative path
                return rel + '.'
            if rel.startswith('/') or rel.startswith('\\') or re.match(r'^([A-Za-z0-9\-_]+):', rel):
                return rel
            if not (base.endswith('/') or base.endswith('\\')):
                return base + '/' + rel
            return base + rel

        def merge_options(
            old: ResolvedBackupOptions,
            new: BackupOptions,
        ) -> ResolvedBackupOptions:
            for key in new:
                if key not in old:
                    raise KeyError(f'Key "{key}" is not allowed in options.')
            return cast(
                ResolvedBackupOptions,
                {
                    **old,
                    **new,
                    'exclude': old['exclude'] + coalesce(new.get('exclude', []), [])
                },
            )

        return cast(
            ResolvedConfig,
            {
                'group': coalesce(new.get('group'), old['group']),
                'src': join_path(old['src'], new.get('src'), force_rel_syntax=True),
                'dst': join_path(old['dst'], new.get('dst'), force_rel_syntax=True),
                'options': merge_options(
                    old['options'],
                    new.get('options', _EMPTY_OPTIONS),
                ),
            },
        )

    @contextmanager
    def config(self, /, **kwargs: Unpack[ConfigKwargs]) -> Generator[None]:
        src = kwargs.get('src')
        dst = kwargs.get('dst')
        both = kwargs.get('both')
        if both is not None:
            if src is not None or dst is not None:
                raise ValueError(
                    'When specifying "both", "src" and "dst" must both be None.'
                )
            src = both
            dst = both

        delta: ConfigKwargs = {
            'group': kwargs.get('group', None),
            'src': src,
            'dst': dst,
            'options': kwargs.get('options', _EMPTY_OPTIONS),
        }

        token = self.__c_config.set(
            self.__merge_config(self.__c_config.get(), delta)
        )
        try:
            yield
        finally:
            self.__c_config.reset(token)

    @staticmethod
    def is_remote_path(path: str):
        if re.match(r'^(([A-Za-z][A-Za-z0-9\-_]+|[0-9\-_])[A-Za-z0-9\-_]*):', path):
            return True
        return False
    
    @staticmethod
    def resolve_location(path: str):
        '''
        Perform realpath on non-remote path, resolving its real location that
        could be safely fed to rclone.
        '''
        if API.is_remote_path(path):
            return path
        return os.path.realpath(path)

    @staticmethod
    def rclone_option_args(options: ResolvedBackupOptions):
        option_args = []
        if options['links'] == 'skip':
            option_args += ['--skip-links']
        elif options['links'] == 'convert':
            option_args += ['--links']
        elif options['links'] == 'follow':
            option_args += ['-L']
        else:
            raise ValueError(f'Unknown link handling: {options["links"]}')
        for exclude in options['exclude']:
            option_args += [ '--exclude', exclude ]
        if len(options['exclude']) != 0:
            option_args += [ '--delete-excluded', '--create-empty-src-dirs' ]
        return option_args

    @staticmethod
    def format_location(path: str):
        '''
        Perform abspath on non-remote path.
        '''
        if API.is_remote_path(path):
            return path
        return os.path.abspath(path)

    @staticmethod
    def __is_src_checkable(src_path: str):
        return not API.is_remote_path(src_path)

    def get_src_path(self, /, **kwargs: Unpack[SrcCheckKwargs]):
        with self.config(**kwargs):
            return self.__get_src_path()
    def __get_src_path(self):
        config = self.__c_config.get()
        src_path = config['src']
        return src_path
    def src_exists(self, /, **kwargs: Unpack[SrcCheckKwargs]) -> bool:
        with self.config(**kwargs):
            return self.__src_exists()
    def __src_exists(self) -> bool:
        def host_path_exists(path: str) -> bool:
            return os.path.exists(path)
        src_path = self.__get_src_path()
        if src_path is None:
            raise ValueError(
                'Cannot check existence of unspecified source path.'
            )
        if not self.__is_src_checkable(src_path):
            raise ValueError(
                f'DSL-internal APIs cannot check remote path: "{src_path}"'
            )
        return host_path_exists(src_path)
    def src_isdir(self, /, **kwargs: Unpack[SrcCheckKwargs]) -> bool:
        with self.config(**kwargs):
            return self.__src_isdir()
    def __src_isdir(self) -> bool:
        src_path = self.__get_src_path()
        if src_path is None:
            raise ValueError(
                'Cannot check existence of unspecified source path.'
            )
        if not self.__is_src_checkable(src_path):
            raise ValueError(
                f'DSL-internal APIs cannot check remote path: "{src_path}"'
            )
        return os.path.isdir(src_path)
    def src_isfile(self, /, **kwargs: Unpack[SrcCheckKwargs]) -> bool:
        with self.config(**kwargs):
            return self.__src_isfile()
    def __src_isfile(self) -> bool:
        src_path = self.__get_src_path()
        if src_path is None:
            raise ValueError(
                'Cannot check existence of unspecified source path.'
            )
        if not self.__is_src_checkable(src_path):
            raise ValueError(
                f'DSL-internal APIs cannot check remote path: "{src_path}"'
            )
        return os.path.isfile(src_path)
    def src_listdir(self, /, **kwargs: Unpack[SrcCheckKwargs]) -> list[str]:
        with self.config(**kwargs):
            return self.__src_listdir()
    def __src_listdir(self) -> list[str]:
        src_path = self.__get_src_path()
        if src_path is None:
            raise ValueError(
                'Cannot check existence of unspecified source path.'
            )
        if not self.__is_src_checkable(src_path):
            raise ValueError(
                f'DSL-internal APIs cannot check remote path: "{src_path}"'
            )
        return os.listdir(src_path)
    def src_readtext(self, /, **kwargs: Unpack[SrcCheckKwargs]) -> str:
        with self.config(**kwargs):
            return self.__src_readtext()
    def __src_readtext(self) -> str:
        src_path = self.__get_src_path()
        if src_path is None:
            raise ValueError(
                'Cannot check existence of unspecified source path.'
            )
        if not self.__is_src_checkable(src_path):
            raise ValueError(
                f'DSL-internal APIs cannot check remote path: "{src_path}"'
            )
        return open(src_path, 'r', encoding='utf-8').read()
    def src_readflatlist(self, /, **kwargs: Unpack[SrcCheckKwargs]) -> list[str]:
        with self.config(**kwargs):
            return self.__src_readflatlist()
    def __src_readflatlist(self) -> list[str]:
        content = self.__src_readtext()
        flatlist = [
            s.strip()
            for s in content.split("\n")
            if s.strip() != '' and s.strip()[0:1] != '#'
        ]
        return flatlist

    def get_dst_path(self, /, **kwargs: Unpack[DstCheckKwargs]):
        with self.config(**kwargs):
            return self.__get_dst_path()
    def __get_dst_path(self):
        config = self.__c_config.get()
        src_path = config['dst']
        return src_path
    def repo(self, /, **kwargs: Unpack[DstCheckKwargs]):
        with self.config(**kwargs):
            return self.__repo()
    def __repo(self):
        dst_path = self.__get_dst_path()
        if dst_path is None:
            raise ValueError(
                'Cannot add unspecified destination repository as backup repo.'
            )
        self.__repos.append(API.format_location(dst_path))

    def backup(self, /, **kwargs: Unpack[ConfigKwargs]) -> None:
        with self.config(**kwargs):
            self.__backup()

    def __backup(self):
        config = self.__c_config.get()
        group = config['group']
        src_path = self.__get_src_path()
        dst_path = self.__get_dst_path()
        options = config['options']

        if src_path is None:
            raise ValueError(
                f'Cannot declare backup "{src_path}" -> "{dst_path}" with unspecified src path.'
            )
        if dst_path is None:
            raise ValueError(
                f'Cannot declare backup "{src_path}" -> "{dst_path}" with unspecified dst path.'
            )

        self.__items.append({
            'group': group,
            'src': API.format_location(src_path),
            'dst': API.format_location(dst_path),
            'options': options
        })

    def declared_items(self):
        return self.__items
    def declared_repos(self):
        return self.__repos

