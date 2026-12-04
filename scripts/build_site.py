"""Rebuild the whole site in dist/: publications first (other pages copy the homepage header),
then the other English pages, the Arabic pages, search metadata, and a final check that fails
the build on any missing link or any draft that reached the site."""
from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parent
for script in ['build_publications.py','build_records.py','build_about.py','build_futures.py','build_sada.py','build_donate.py','build_arabic.py','build_seo.py','sync_asset_versions.py','check_site.py']:
 subprocess.run([sys.executable,str(root/script)],check=True)
