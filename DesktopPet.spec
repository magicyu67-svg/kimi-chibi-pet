# -*- mode: python ; coding: utf-8 -*-
import os

ROOT = os.path.abspath(SPECPATH)
ASSETS = os.path.join(ROOT, 'assets')

datas = [
    (os.path.join(ASSETS, 'source_character.jpg'), 'assets'),
    (os.path.join(ASSETS, 'pet.png'), 'assets'),
    (os.path.join(ASSETS, 'work_source.png'), 'assets'),
    (os.path.join(ASSETS, 'rest_source.png'), 'assets'),
    (os.path.join(ASSETS, 'pet_work.png'), 'assets'),
    (os.path.join(ASSETS, 'pet_rest.png'), 'assets'),
    (os.path.join(ASSETS, 'permission_source.png'), 'assets'),
    (os.path.join(ASSETS, 'pet_permission.png'), 'assets'),
    (os.path.join(ASSETS, 'app.ico'), 'assets'),
    (os.path.join(ROOT, 'config.json'), '.'),
]

a = Analysis(
    [os.path.join(ROOT, 'run_entry.py')],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=[
        'bleak.backends.winrt.client',
        'bleak.backends.winrt.scanner',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'rembg', 'onnxruntime',
        'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineQuick',
        'PySide6.QtQuick', 'PySide6.QtQml',
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='DesktopPet',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(ASSETS, 'app.ico'),
)
