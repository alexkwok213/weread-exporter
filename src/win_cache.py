"""Find local Androws cache candidates from Windows installation records."""
import os
from pathlib import Path
import re
import winreg

ANDROWS_KEY = r'SOFTWARE\Tencent\Androws'
UNINSTALL_KEY = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'


def registry_values(key, names):
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                handle = winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view)
            except OSError:
                continue
            values = {}
            with handle as opened:
                for name in names:
                    try:
                        values[name] = winreg.QueryValueEx(opened, name)[0]
                    except OSError:
                        pass
            yield values


def local_path(value):
    if not isinstance(value, str):
        return None
    path = Path(os.path.expandvars(value.strip().strip('"')))
    if path.is_absolute() and len(path.drive) == 2 and path.drive.endswith(':'):
        return path
    return None


def install_root(folder):
    return next((part.parent for part in (folder, *folder.parents) if part.name.casefold() == 'application'),
                folder)


def registered_installations():
    roots = []
    for values in registry_values(ANDROWS_KEY, ('AndrowsData', 'InstallPath')):
        if data := local_path(values.get('AndrowsData')):
            roots.append(data)
        if location := local_path(values.get('InstallPath')):
            roots.append(install_root(location))

    installed = False
    for product in ('com.tencent.weread', 'Androws-ms', 'Androws'):
        for values in registry_values(f'{UNINSTALL_KEY}\\{product}',
                                      ('InstallLocation', 'UninstallString', 'DisplayIcon')):
            if product == 'com.tencent.weread':
                installed = True
            if location := local_path(values.get('InstallLocation')):
                roots.append(install_root(location))
            for key in ('UninstallString', 'DisplayIcon'):
                value = values.get(key)
                if not isinstance(value, str):
                    continue
                # The registry command supplies a path hint. Only extract its filename.
                match = re.match(r'^\s*(?:"([^"]+)"|(.+?\.(?:exe|ico))(?=\s|,|$))', value, re.I)
                if match and (launcher := local_path(match[1] or match[2])):
                    roots.append(install_root(launcher.parent))
    return installed, roots


def default_installations():
    for key in ('ProgramFiles', 'ProgramFiles(x86)', 'ProgramData', 'LOCALAPPDATA', 'APPDATA'):
        if base := local_path(os.environ.get(key)):
            yield base / 'Tencent/Androws'
            yield base / 'Tencent/AndrowsData'
    for letter in 'CDEFGHIJKLMNOPQRSTUVWXYZ':
        yield Path(f'{letter}:/Program Files/Tencent/Androws')


def cache_candidates(roots):
    for root in roots:
        if root.suffix.lower() == '.vhd':
            yield root
        else:
            yield root / 'Image/data.vhd'
            yield root / 'data.vhd'
