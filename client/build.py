"""Сборка lombard_agent.exe через PyInstaller."""

import shutil
import subprocess
import sys
from pathlib import Path


def _cleanup(root: Path) -> None:
    """Удалить сборочные артефакты (build/, dist/, .spec)."""
    build_dir = root / "build"
    spec_file = root / "lombard_agent.spec"
    dist_dir = root / "dist"
    if build_dir.exists():
        shutil.rmtree(build_dir)
        print(f"Удалено: {build_dir}")
    if dist_dir.exists():
        shutil.rmtree(dist_dir)
        print(f"Удалено: {dist_dir}")
    if spec_file.exists():
        spec_file.unlink()
        print(f"Удалено: {spec_file}")


def main() -> None:
    try:
        import PyInstaller.__main__  # noqa: F401
    except ImportError:
        print("Установите PyInstaller: pip install pyinstaller")
        sys.exit(1)

    root = Path(__file__).resolve().parent
    release_dir = root.parent / "lombard_agent"
    release_dir.mkdir(parents=True, exist_ok=True)

    config_src = root / "config" / "client_config.yaml"
    if not config_src.exists():
        print("Предупреждение: config/client_config.yaml не найден, в сборку не включён.")

    args = [
        "--onefile",
        "--name", "lombard_agent",
        "--clean",
        "--noconfirm",
        "--hidden-import", "tzdata",
        "--distpath",
        str(release_dir),
        "--workpath",
        str(root / "build"),
    ]
    if config_src.exists():
        sep = ";" if sys.platform == "win32" else ":"
        args.extend(["--add-data", str(config_src) + sep + "config"])

    args.append(str(root / "launcher.py"))

    subprocess.run(
        [sys.executable, "-m", "PyInstaller"] + args,
        check=True,
        cwd=str(root),
    )

    _cleanup(root)

    exe_name = "lombard_agent.exe" if sys.platform == "win32" else "lombard_agent"
    release_exe = release_dir / exe_name
    print(f"Готово: {release_exe}")


if __name__ == "__main__":
    main()
