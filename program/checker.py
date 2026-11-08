from pathlib import Path
from typing import Sequence, Set, Tuple, TypedDict

from api import BackupItem

BACKUP_METADATA_FILE_NAME = '_BackupMetadata.yml'

class AllInfo(TypedDict):
    items: list[BackupItem]
    dests: list[str]
    repos: list[str]
    groups: list[str]

def get_out_of_repo_dests(dests: Sequence[str], repos: Sequence[str]):
    repo_paths = list(map(Path, repos))
    ret: list[str] = []
    for dest in dests:
        if not any(map(lambda r: r in [Path(dest), *Path(dest).parents], repo_paths)):
            ret.append(dest)
    return ret

def get_in_dest_repos(dests: Sequence[str], repos: Sequence[str]):
    dest_set = set(map(Path, dests))
    ret: list[str] = []
    for repo in repos:
        if dest_set.intersection(Path(repo).parents):
            ret.append(repo)
    return ret

def get_in_dest_dests(dests: Sequence[str], repos: Sequence[str]):
    dest_set = set(map(Path, dests))
    ret: list[str] = []
    for dest in dests:
        if dest_set.intersection(Path(dest).parents):
            ret.append(dest)
    return ret

def get_in_repo_repos(dests: Sequence[str], repos: Sequence[str]):
    repo_set = set(map(Path, repos))
    ret: list[str] = []
    for repo in repos:
        if repo_set.intersection(Path(repo).parents):
            ret.append(repo)
    return ret

def get_toolkit_containing_repos(dests: Sequence[str], repos: Sequence[str]):
    ret: list[str] = []
    for repo in repos:
        if Path(repo) in Path(__file__).parents:
            ret.append(repo)
    return ret

def get_repos_touched_by_items(repos: list[str], items: list[BackupItem]):
    ret: list[str] = []
    for repo in repos:
        for item in items:
            dst_path = Path(item['dst'])
            if Path(repo) in [ dst_path, *dst_path.parents ]:
                ret.append(repo)
                break
    return ret

def get_dest_in_repo_meaningful_paths(repos: list[str], all_info: AllInfo) -> Set[Path]:
    repo_paths = list(map(Path, repos))
    dest_paths = list(map(Path, all_info['dests']))
    repo_set = set(repo_paths)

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
    return meaningful_paths_set

def get_repo_mapping_and_strays(
    repo: str, all_info: AllInfo,
    dest_set: Set[Path],
    meaningful_paths: Set[Path]
) -> Tuple[dict[str, str], list[str]]:
    dst_to_src: dict[Path, str] = {}
    for item in all_info['items']:
        dst_to_src[Path(item['dst'])] = item['src']    
    def traverse(cd: Path, recv_mapping: dict[str, str], recv_strays: list[str], spec: str='.'):
        if cd not in meaningful_paths:
            if spec == f'./{BACKUP_METADATA_FILE_NAME}':
                # Ignore legitimate backup metadata file
                return
            if cd.name.startswith('.') and cd.is_file():
                # Ignore regular dotfiles (but not dotdirs)
                return
            # Collect this path as stray. No need to further traverse.
            recv_strays.append(spec + ('/' if cd.is_dir() else ''))
            return
        if cd in dest_set:
            recv_mapping[spec] = dst_to_src[cd]
            # Dest dirs are meant to be opaque.
            return
        if not cd.is_dir():
            return
        for subdir in cd.iterdir():
            traverse(subdir, recv_mapping, recv_strays, spec + '/' + subdir.name)
    strays: list[str] = []
    mapping: dict[str, str] = {}
    traverse(Path(repo), mapping, strays)

    return mapping, strays
