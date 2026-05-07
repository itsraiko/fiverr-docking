#!/usr/bin/env python3
"""
Kurulum kontrol scripti — eksik paketleri tespit eder ve kurulum komutlarını gösterir.
Çalıştır: python3 check_requirements.py
"""

import subprocess
import sys
import shutil


def check_python_package(name, import_name=None):
    import_name = import_name or name
    try:
        __import__(import_name)
        mod = sys.modules[import_name]
        version = getattr(mod, "__version__", "?")
        print(f"  ✓ {name} ({version})")
        return True
    except ImportError:
        print(f"  ✗ {name}  → EKSİK")
        return False


def check_binary(name):
    path = shutil.which(name)
    if path:
        try:
            result = subprocess.run([name, "--version"], capture_output=True, text=True)
            ver = (result.stdout + result.stderr).split("\n")[0][:60]
            print(f"  ✓ {name}  ({ver})")
        except Exception:
            print(f"  ✓ {name}  (bulundu: {path})")
        return True
    else:
        print(f"  ✗ {name}  → EKSİK")
        return False


print("=" * 50)
print("  Paket Kontrol Raporu")
print("=" * 50)

print("\n[Python paketleri]")
missing_pip = []
for pkg, imp in [("requests", None), ("pandas", None), ("openpyxl", None)]:
    if not check_python_package(pkg, imp):
        missing_pip.append(pkg)

print("\n[Sistem araçları]")
missing_sys = []
for binary in ["obabel"]:
    if not check_binary(binary):
        missing_sys.append(binary)

print("\n[QuickVina-GPU 2.1 — manuel kurulum gerekir]")
qvina_found = False
for candidate in ["qvina-gpu", "QuickVina-GPU", "qvina2-gpu", "./qvina-gpu"]:
    if shutil.which(candidate):
        print(f"  ✓ QuickVina-GPU  ({candidate})")
        qvina_found = True
        break
if not qvina_found:
    print("  ✗ QuickVina-GPU  → EKSİK")

# ─── Kurulum önerileri ─────────────────────────────────────────
print("\n" + "=" * 50)
print("  Kurulum Komutları")
print("=" * 50)

if missing_pip:
    print("\n[pip — Python paketleri]")
    print(f"  pip install {' '.join(missing_pip)}")
else:
    print("\n  ✓ Tüm Python paketleri mevcut")

if missing_sys:
    print("\n[Open Babel — sistem paketi]")
    print("  Ubuntu/Debian:")
    print("    sudo apt update && sudo apt install openbabel")
    print("\n  Conda:")
    print("    conda install -c conda-forge openbabel")
else:
    print("\n  ✓ Open Babel mevcut")

if not qvina_found:
    print("\n[QuickVina-GPU 2.1]")
    print("  GitHub: https://github.com/DeltaGroupNJUPT/QuickVina-GPU-2.1")
    print("  1. Derle veya binary indir")
    print("  2. Binary'i PATH'e ekle veya run_docking.py içinde tam yolu ver:")
    print('     QUICKVINA_BIN = "/tam/yol/qvina-gpu"')
else:
    print("\n  ✓ QuickVina-GPU mevcut")

print("\n" + "=" * 50)
