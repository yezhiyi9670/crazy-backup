from pathlib import Path
from typing import Sequence

def get_out_of_repo_dests(dests: Sequence[str], repos: Sequence[str]):
    repo_paths = list(map(Path, repos))
    ret: list[str] = []
    for dest in dests:
        if not any(map(lambda r: r in Path(dest).parents, repo_paths)):
            ret.append(dest)
    return ret
