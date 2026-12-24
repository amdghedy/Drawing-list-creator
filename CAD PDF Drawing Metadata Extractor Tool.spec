# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[('tools/libredwg', 'tools/libredwg')],
    hiddenimports=['config_manager', 'exporters.excel_exporter', 'extractors.pdf_extractor', 'extractors.unified_extractor', 'extractors.cad_extractor', 'extractors.dwg_reader', 'ui.main_window', 'ui.mapping_dialog', 'ui.visual_grid_picker'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['torch', 'torchvision', 'torchaudio'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='CAD PDF Drawing Metadata Extractor Tool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
