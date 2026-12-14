"""Start the local demo by default. Model mode requires prebuilt indexes."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

if __name__ == "__main__":
    if "--full" not in sys.argv and not {"--help", "-h"}.intersection(sys.argv):
        subprocess.run([sys.executable, str(ROOT / "知识库" / "build_kb.py")], check=True)
    sys.path.insert(0, str(ROOT / "内测产品"))
    from server import main
    main()
