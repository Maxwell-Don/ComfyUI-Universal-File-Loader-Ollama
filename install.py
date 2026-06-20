import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def run_pip(requirements):
    path = ROOT / requirements
    if not path.exists():
        raise FileNotFoundError(path)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(path)])


def main():
    run_pip("requirements.txt")
    run_pip("requirements-documents.txt")
    print("Installation complete. Restart ComfyUI to load the nodes.")


if __name__ == "__main__":
    main()
