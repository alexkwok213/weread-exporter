# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH).parent
datas, binaries, hiddenimports = collect_all('ext4')
icon = str(root / 'icons/windows.ico')
datas.append((icon, 'icons'))
sdk = root / 'build/webview2-sdk'
for name in ('Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll',
             'WebView2Loader.dll', 'LICENSE.txt', 'NOTICE.txt'):
    sdk_file = sdk / name
    if not sdk_file.is_file():
        raise SystemExit('Run python scripts/fetch_webview2.py before building the Windows desktop.')
    datas.append((str(sdk_file), 'webview2-sdk'))
datas.append((str(root / 'src/win_web'), 'win_web'))
a = Analysis([str(root / 'src/win_entry.py')], pathex=[str(root / 'src')],
             binaries=binaries, datas=datas, hiddenimports=hiddenimports)
pyz = PYZ(a.pure)
desktop = EXE(pyz, a.scripts, [], exclude_binaries=True, name='WeReadWindows', console=False, icon=icon)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name='weread-exporter', console=True)
bundle = COLLECT(desktop, cli, a.binaries, a.datas, name='WeReadWindows')
