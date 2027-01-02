# pyinstaller spec for the downloadable app.
#
#   pyinstaller packaging/sekka.spec
#
#   macos     dist/Sekka.app
#   windows   dist/Sekka/Sekka.exe
#   linux     dist/Sekka/Sekka   (used to check the build)
#
# the bundle identifier is the one the app had under its first name, so that what a mac
# was told to allow it is still allowed.
#
# pyinstaller cannot build for another system, so each one builds its own
# (.github/workflows/release.yml).
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "src"))
from gt7endurance import __version__

mac, windows = sys.platform == "darwin", sys.platform == "win32"
# a window of its own on the desktop systems; a console elsewhere, or when asked for
console = not (mac or windows) or os.environ.get("GT7_BUILD_CONSOLE") == "1"

analysis = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT / "src")],
    # the pages and the car and track tables
    datas=collect_data_files("gt7endurance"),
    hiddenimports=["tkinter"],
    excludes=["pytest"],
)
archive = PYZ(analysis.pure)
program = EXE(archive, analysis.scripts, [], exclude_binaries=True,
              name="Sekka", console=console,
              icon=str(ROOT / "packaging" / "sekka.ico") if windows else None)
folder = COLLECT(program, analysis.binaries, analysis.datas, name="Sekka")

if mac:
    BUNDLE(
        folder,
        name="Sekka.app",
        icon=str(ROOT / "packaging" / "sekka.icns"),
        bundle_identifier="app.gt7endurance.tracker",
        version=__version__,
        info_plist={
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.sports",
            "NSLocalNetworkUsageDescription":
                "Finds your PlayStation on this network and receives Gran Turismo 7 "
                "telemetry from it.",
            "NSHumanReadableCopyright":
                "A community tool for use with Gran Turismo 7. Not affiliated with Sony "
                "or Polyphony Digital.",
        },
    )
