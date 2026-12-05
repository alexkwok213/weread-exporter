# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH).parent
datas, binaries, hiddenimports = collect_all('ext4')
icon = str(root / 'icons/windows.ico')
datas.append((icon, 'icons'))
a = Analysis([str(root / 'src/win_entry.py')], pathex=[str(root / 'src')],
             binaries=binaries, datas=datas, hiddenimports=hiddenimports)
pyz = PYZ(a.pure)
desktop = EXE(pyz, a.scripts, [], exclude_binaries=True, name='WeReadWindows', console=False, icon=icon)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name='weread-exporter', console=True)
bundle = COLLECT(desktop, cli, a.binaries, a.datas, name='WeReadWindows')
