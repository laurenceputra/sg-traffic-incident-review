"""Test-only configuration for the optional connector."""
import importlib.util
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/singapore-traffic-google-drive/scripts"
SCRIPT = SCRIPTS / "drive.py"
CONFIG = dict(backend="drive", source_folder_id="sources", folder_id="reports",
              asset_folder_id="assets", writer_doc_id="writer")

# Keep the companion off sys.path so core tests cannot import it accidentally.
_spec = importlib.util.spec_from_file_location("drive_storage", SCRIPTS / "storage.py")
storage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(storage)
