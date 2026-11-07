from pathlib import Path
from typing import Sequence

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
