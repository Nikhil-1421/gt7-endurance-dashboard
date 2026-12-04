# pyinstaller spec for the downloadable app.
#
#   pyinstaller packaging/gt7-endurance-tracker.spec
#
#   macos     dist/GT7 Endurance Tracker.app
#   windows   dist/GT7EnduranceTracker/GT7EnduranceTracker.exe
#   linux     dist/GT7EnduranceTracker/GT7EnduranceTracker   (used to check the build)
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
              name="GT7EnduranceTracker", console=console)
folder = COLLECT(program, analysis.binaries, analysis.datas, name="GT7EnduranceTracker")

if mac:
    BUNDLE(
        folder,
        name="GT7 Endurance Tracker.app",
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
