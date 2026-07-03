# scripts/manual_sync.py
"""
# 1. Clone or locate their project locally
# 2. Make your fixes
# 3. Run the script
python scripts/manual_sync.py preview-cognix-6bd9bb47-b054-4e54-be93-f30ea13de9b6 ./path/to/their/project
"""
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.dokku.cognix_hub_dokku import CognixHubDokku

# Pass app name and local path as args
# Usage: python scripts/manual_sync.py <app-name> <local-project-path>
app_name = sys.argv[1]
local_path = sys.argv[2]

dokku = CognixHubDokku(app_name=app_name, project_id="manual-fix")
print(f"Syncing {local_path} to {app_name}...")

success, msg = dokku.sync_code(local_path=local_path, force_restart=True)
print(f"{'✓' if success else '✗'} {msg}")