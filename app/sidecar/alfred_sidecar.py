"""Ponto de entrada do sidecar empacotado (PyInstaller): o mesmo alfred.py, sem Python do sistema."""
import sys

import alfred

if __name__ == "__main__":
    sys.exit(alfred.main())
