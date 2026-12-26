"""以路徑維護加入順序、合併順序與勾選狀態。"""

from collections.abc import Iterable
from os.path import splitext, normcase, realpath


class FileSelection:
    def __init__(self):
        self._paths: list[str] = []
        self._merge_paths: list[str] = []
        self._checked: set[str] = set()

    @property
    def paths(self) -> list[str]:
        return self._paths.copy()

    @property
    def merge_paths(self) -> list[str]:
        return self._merge_paths.copy()

    @property
    def checked_paths(self) -> set[str]:
        return self._checked.copy()

    @property
    def selected_paths(self) -> list[str]:
        return [path for path in self._merge_paths if path in self._checked]

    def add(self, paths: Iterable[str]) -> bool:
        added = False
        known = {normcase(realpath(path)) for path in self._paths}
        for path in paths:
            identity = normcase(realpath(path))
            if identity not in known and splitext(path)[1].lower() in (".pdf", ".doc", ".docx"):
                known.add(identity)
                self._paths.append(path)
                self._merge_paths.append(path)
                self._checked.add(path)
                added = True
        return added

    def remove(self, index: int) -> None:
        path = self._paths.pop(index)
        self._merge_paths.remove(path)
        self._checked.discard(path)

    def clear(self) -> None:
        self._paths.clear()
        self._merge_paths.clear()
        self._checked.clear()

    def move(self, position: int, direction: int) -> None:
        target = position + direction
        if 0 <= position < len(self._merge_paths) and 0 <= target < len(self._merge_paths):
            self._merge_paths[position], self._merge_paths[target] = (
                self._merge_paths[target], self._merge_paths[position])

    def set_checked(self, position: int, checked: bool) -> None:
        if not 0 <= position < len(self._merge_paths):
            return
        path = self._merge_paths[position]
        if checked:
            self._checked.add(path)
        else:
            self._checked.discard(path)

    def toggle_all(self) -> None:
        if len(self._checked) == len(self._merge_paths):
            self._checked.clear()
        else:
            self._checked.update(self._merge_paths)
