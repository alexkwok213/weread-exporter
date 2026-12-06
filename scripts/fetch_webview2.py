"""Fetch the official x64 WebView2 SDK files used by the Windows desktop host."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

VERSION = '1.0.3650.58'
SHA256 = '911a472128c82ac8baa0c486c23342cc9dd6e7dc50d754e676726642ca065c60'
ROOT = Path(__file__).resolve().parents[1] / 'build/webview2-sdk'
FILES = ('lib/net462/Microsoft.Web.WebView2.Core.dll',
         'lib/net462/Microsoft.Web.WebView2.WinForms.dll',
         'runtimes/win-x64/native/WebView2Loader.dll', 'LICENSE.txt', 'NOTICE.txt')


def main():
    package = f'microsoft.web.webview2.{VERSION}.nupkg'
    ROOT.mkdir(parents=True, exist_ok=True)
    cached = ROOT / package
    if cached.is_file():
        data = cached.read_bytes()
    else:
        url = f'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{VERSION}/{package}'
        with urlopen(url, timeout=45) as response:
            data = response.read()
    if sha256(data).hexdigest() != SHA256:
        raise SystemExit(f'WebView2 SDK checksum mismatch: {cached}')
    if not cached.exists():
        cached.write_bytes(data)
    with ZipFile(BytesIO(data)) as archive:
        for member in FILES:
            (ROOT / Path(member).name).write_bytes(archive.read(member))
    print(f'Prepared WebView2 SDK {VERSION} in {ROOT}')


if __name__ == '__main__':
    main()
