"""Version and Windows release lookup shared by the desktop and CLI."""
import json
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from xml.etree import ElementTree

VERSION = '2.7.0'
_REPO = 'alexkwok213/weread-exporter'
RELEASES_URL = f'https://github.com/{_REPO}/releases'
_API_URL = f'https://api.github.com/repos/{_REPO}/releases?per_page=100'
_INSTALLER = 'WeReadExporter-Windows-x64-Setup.exe'


def version_number(tag):
    if not isinstance(tag, str):
        return None
    match = re.fullmatch(r'v?([0-9]+)\.([0-9]+)\.([0-9]+)', tag)
    return tuple(map(int, match.groups())) if match else None


def _read(url):
    request = Request(url, headers={'User-Agent': f'WeReadExporter/{VERSION}',
                                    'Accept': 'application/vnd.github+json' if url == _API_URL else '*/*'})
    with urlopen(request, timeout=8) as response:
        return response.read()


def latest_windows_release():
    """Return the newest release tag that has a Windows installer."""
    try:
        releases = json.loads(_read(_API_URL))
    except HTTPError as exc:
        if exc.code not in (403, 429):
            raise
        return _public_windows_release()

    if not isinstance(releases, list):
        raise ValueError('GitHub 发布信息格式异常')
    candidates = []
    for release in releases:
        if not isinstance(release, dict) or release.get('draft') or release.get('prerelease'):
            continue
        tag = release.get('tag_name')
        version = version_number(tag)
        assets = release.get('assets')
        if version and isinstance(assets, list):
            if any(isinstance(asset, dict) and asset.get('name') == _INSTALLER for asset in assets):
                candidates.append((version, tag))
    if not candidates:
        raise ValueError('未找到 Windows 正式发布')
    return max(candidates)[1]


def _public_windows_release():
    # The public release feed remains available when the REST API rate limits requests.
    try:
        feed = ElementTree.fromstring(_read(RELEASES_URL + '.atom'))
    except ElementTree.ParseError as exc:
        raise ValueError('GitHub 发布订阅格式异常') from exc
    prefix = RELEASES_URL + '/tag/'
    candidates = []
    for link in feed.findall('{*}entry/{*}link'):
        url = link.get('href', '')
        if url.startswith(prefix):
            tag = url[len(prefix):]
            version = version_number(tag)
            if version:
                candidates.append((version, tag))
    for _, tag in sorted(candidates, reverse=True):
        assets = _read(f'{RELEASES_URL}/expanded_assets/{tag}')
        href = f'/{_REPO}/releases/download/{tag}/{_INSTALLER}'
        if f'href="{href}"'.encode() in assets:
            return tag
    raise ValueError('未找到 Windows 正式发布')
