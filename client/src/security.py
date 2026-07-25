"""Валидация путей и контроль доступа к файлам."""

import glob
import logging
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import ClientConfig

logger = logging.getLogger(__name__)


class AccessDeniedError(PermissionError):
    """Доступ к пути запрещён (вне allowed_roots, в denied_paths или path traversal)."""

    def __init__(self, message: str, path: str = ""):
        super().__init__(message)
        self.path = path


class PathValidator:
    """Проверка путей на допустимость (allowed_roots, denied_paths, path traversal)."""

    def __init__(self, config: "ClientConfig"):
        self.allowed_roots = [os.path.realpath(os.path.abspath(r)) for r in config.access.allowed_roots]
        self.denied_paths = [os.path.realpath(os.path.abspath(d)) for d in config.access.denied_paths]
        self.allowed_extensions = list(config.access.allowed_extensions) if config.access.allowed_extensions else []
        self.max_file_size_mb = config.access.max_file_size_mb
        self.debug_paths = (os.getenv("LOMBARD_DEBUG_PATHS", "").strip().lower() in ("1", "true", "yes", "on"))

    def _log(self, message: str, *args) -> None:
        if self.debug_paths:
            logger.info("[PATH_DEBUG] " + message, *args)

    def _find_matched_root(self, resolved: str) -> str:
        for root in self.allowed_roots:
            if resolved == root or resolved.startswith(root + os.sep):
                return root
        return ""

    def _resolve_path(self, path: str) -> str:
        """Нормализовать и разрешить путь (realpath)."""
        original = path
        path = os.path.normpath((path or "").strip())
        self._log("_resolve_path input=%r normalized=%r", original, path)
        if not os.path.isabs(path):
            if not self.allowed_roots:
                raise AccessDeniedError("No allowed roots configured", path)

            # Поддержка путей с префиксом имени корня:
            # Downloads/file.txt -> C:\Users\...\Downloads\file.txt
            path_lower = path.lower()
            for root in self.allowed_roots:
                root_name = os.path.basename(root.rstrip(os.sep)).lower()
                if root_name == path_lower:
                    self._log("matched root by exact name: input=%r root=%r", path, root)
                    return root
                prefix = root_name + os.sep
                if path_lower.startswith(prefix):
                    suffix = path[len(root_name):].lstrip("\\/")
                    resolved_prefixed = os.path.realpath(os.path.abspath(os.path.join(root, suffix)))
                    self._log(
                        "matched root by prefix: input=%r root=%r suffix=%r resolved=%r",
                        path, root, suffix, resolved_prefixed,
                    )
                    return resolved_prefixed

            # Ищем существующий путь в каждом из корней. Если имя есть и как файл, и как папка
            # в разных корнях — предпочитаем каталог (иначе list_folder на «photo_and_price»
            # цеплялся к первому совпадению-файлу).
            candidates: list[tuple[str, str]] = []
            for root in self.allowed_roots:
                candidate = os.path.realpath(os.path.abspath(os.path.join(root, path)))
                if os.path.exists(candidate):
                    candidates.append((root, candidate))
            if candidates:
                for root, cand in candidates:
                    if os.path.isdir(cand):
                        self._log("found existing dir candidate: input=%r root=%r resolved=%r", path, root, cand)
                        return cand
                root0, first = candidates[0]
                self._log("found existing file candidate: input=%r root=%r resolved=%r", path, root0, first)
                return first
            # Фолбэк — первый корень
            path = os.path.join(self.allowed_roots[0], path)
            self._log("fallback to first root: resolved=%r", path)
        path = os.path.abspath(path)
        path = os.path.realpath(path)
        self._log(
            "_resolve_path output=%r exists=%s is_dir=%s is_file=%s",
            path, os.path.exists(path), os.path.isdir(path), os.path.isfile(path),
        )
        return path

    def _inside_roots(self, resolved: str) -> bool:
        """Проверить, что путь внутри одного из allowed_roots."""
        for root in self.allowed_roots:
            if resolved == root or resolved.startswith(root + os.sep):
                return True
        return False

    def _inside_denied(self, resolved: str) -> bool:
        """Проверить, что путь не в denied_paths."""
        for denied in self.denied_paths:
            if resolved == denied or resolved.startswith(denied + os.sep):
                return True
        return False

    def validate_read_path(self, path: str) -> str:
        """Проверить путь для чтения: внутри allowed_roots, не в denied_paths, без path traversal."""
        resolved = self._resolve_path(path)
        matched_root = self._find_matched_root(resolved)
        self._log(
            "validate_read_path input=%r resolved=%r matched_root=%r inside_roots=%s inside_denied=%s",
            path, resolved, matched_root, self._inside_roots(resolved), self._inside_denied(resolved),
        )
        if not self._inside_roots(resolved):
            raise AccessDeniedError(f"Path is outside allowed roots: {path}", path)
        if self._inside_denied(resolved):
            raise AccessDeniedError(f"Path is in denied list: {path}", path)
        return resolved

    def resolve_path_for_list_folder(self, path: str) -> str:
        """Путь для list_folder: если resolve попал в файл — ищем одноимённый каталог в других корнях.

        Также пробуем последний сегмент пути (имя папки) под каждым корнем, если прямой resolve не каталог.
        """
        resolved = self.validate_read_path(path)
        rp = os.path.realpath(resolved)
        if os.path.isdir(rp):
            return resolved
        if os.path.isfile(rp):
            bn = os.path.basename(rp)
            for root in self.allowed_roots:
                alt = os.path.realpath(os.path.abspath(os.path.join(root, bn)))
                if os.path.isdir(alt) and self._inside_roots(alt) and not self._inside_denied(alt):
                    self._log("list_folder: file %r -> dir %r", rp, alt)
                    return alt
        logical = (path or "").strip().replace("\\", "/")
        segments = [s for s in logical.split("/") if s and s not in (".", "..")]
        if segments:
            leaf = segments[-1]
            for root in self.allowed_roots:
                alt = os.path.realpath(os.path.abspath(os.path.join(root, leaf)))
                if os.path.isdir(alt) and self._inside_roots(alt) and not self._inside_denied(alt):
                    self._log("list_folder: by leaf %r -> %r", leaf, alt)
                    return alt
        return resolved

    def validate_write_path(self, path: str) -> str:
        """Проверить путь для записи: внутри allowed_roots, не в denied_paths."""
        resolved = self._resolve_path(path)
        matched_root = self._find_matched_root(resolved)
        self._log(
            "validate_write_path input=%r resolved=%r matched_root=%r inside_roots=%s inside_denied=%s",
            path, resolved, matched_root, self._inside_roots(resolved), self._inside_denied(resolved),
        )
        if not self._inside_roots(resolved):
            raise AccessDeniedError(f"Path is outside allowed roots: {path}", path)
        if self._inside_denied(resolved):
            raise AccessDeniedError(f"Path is in denied list: {path}", path)
        return resolved

    def mkdirs_under_allowed(self, dir_path: str) -> None:
        """Создать каталог (и родителей), только внутри allowed_roots и не в denied_paths."""
        if not (dir_path or "").strip() or dir_path in (".", os.sep):
            return
        resolved = os.path.normpath(os.path.abspath(dir_path))
        if not self._inside_roots(resolved):
            raise AccessDeniedError(f"Path outside allowed roots: {dir_path}", dir_path)
        if self._inside_denied(resolved):
            raise AccessDeniedError(f"Path in denied list: {dir_path}", dir_path)
        os.makedirs(resolved, exist_ok=True)

    def resolve_file_path(self, path: str) -> str:
        """Резолвить путь к файлу, добавляя расширение если оно отсутствует.

        Если путь уже указывает на существующий файл — возвращает его.
        Если файл не найден и имя без расширения — ищет path.* в той же директории.
        Если и это не помогло — выполняет глобальный поиск по basename внутри allowed_roots.
        При единственном совпадении возвращает полный путь, иначе — оригинальный resolved.
        """
        resolved = self.validate_read_path(path)
        if os.path.exists(resolved):
            return resolved
        basename = os.path.basename(os.path.normpath((path or "").strip()))
        if not self._has_known_extension(basename):
            candidates = [
                f for f in glob.glob(resolved + ".*")
                if os.path.isfile(f) and self._inside_roots(os.path.abspath(f))
            ]
            if len(candidates) == 1:
                return candidates[0]
        matches = self.find_files_by_basename(basename)
        if len(matches) == 1:
            return matches[0]
        return resolved

    def find_files_by_basename(self, basename: str) -> list[str]:
        """Все файлы с данным именем внутри allowed_roots, рекурсивно.

        Если basename не содержит известного расширения, ищет также по маске basename.*
        (пользователи часто называют файлы без расширения).
        """
        bn = os.path.basename(os.path.normpath((basename or "").strip()))
        if not bn or bn in (".", ".."):
            return []
        patterns = [bn]
        if not self._has_known_extension(bn):
            patterns.append(bn + ".*")
        found: list[str] = []
        seen: set[str] = set()
        for root in self.allowed_roots:
            if not os.path.isdir(root):
                continue
            for pat in patterns:
                for fp in glob.iglob(os.path.join(glob.escape(root), "**", pat), recursive=True):
                    if not os.path.isfile(fp):
                        continue
                    resolved = os.path.realpath(os.path.abspath(fp))
                    if resolved in seen:
                        continue
                    if not self._inside_roots(resolved) or self._inside_denied(resolved):
                        continue
                    seen.add(resolved)
                    found.append(resolved)
        return found

    def validate_extension(self, path: str) -> bool:
        """Проверить, что расширение файла в allowed_extensions (если список задан)."""
        if not self.allowed_extensions:
            return True
        ext = os.path.splitext(path)[1].lower()
        return ext in [e.lower() for e in self.allowed_extensions]

    def _has_known_extension(self, basename: str) -> bool:
        """Определить, есть ли у имени файла реальное расширение, а не просто точки в названии."""
        ext = os.path.splitext((basename or "").strip())[1].lower()
        if not ext:
            return False
        allowed = {e.lower() for e in self.allowed_extensions if isinstance(e, str)}
        if allowed:
            return ext in allowed
        return bool(re.fullmatch(r"\.[a-z0-9]{1,5}", ext))

    def validate_file_size(self, path: str) -> bool:
        """Проверить, что размер файла не превышает max_file_size_mb."""
        if not os.path.isfile(path):
            return False
        size_mb = os.path.getsize(path) / (1024 * 1024)
        return size_mb <= self.max_file_size_mb

    def get_relative_path(self, absolute_path: str) -> str:
        """Вернуть отображаемый относительный путь относительно первого allowed_root."""
        abs_norm = os.path.normpath(absolute_path)
        for root in self.allowed_roots:
            root_norm = os.path.normpath(root)
            if abs_norm == root_norm or abs_norm.startswith(root_norm + os.sep):
                rel = os.path.relpath(abs_norm, root_norm)
                return rel.replace("\\", "/") if os.sep == "\\" else rel
        return absolute_path

    def get_root_name(self, absolute_path: str) -> str:
        """Имя корневой папки allowed_root, в которой лежит путь."""
        abs_norm = os.path.normpath(absolute_path)
        for root in self.allowed_roots:
            root_norm = os.path.normpath(root)
            if abs_norm == root_norm or abs_norm.startswith(root_norm + os.sep):
                return os.path.basename(root_norm.rstrip(os.sep)) or root_norm
        return ""

    def get_rooted_relative_path(self, absolute_path: str) -> str:
        """Относительный путь с префиксом имени корня: RootName/sub/path."""
        abs_norm = os.path.normpath(absolute_path)
        for root in self.allowed_roots:
            root_norm = os.path.normpath(root)
            if abs_norm == root_norm or abs_norm.startswith(root_norm + os.sep):
                root_name = os.path.basename(root_norm.rstrip(os.sep)) or root_norm
                rel = os.path.relpath(abs_norm, root_norm)
                if rel in (".", ""):
                    return root_name
                rel_norm = rel.replace("\\", "/") if os.sep == "\\" else rel
                return f"{root_name}/{rel_norm}"
        return absolute_path
