"""JSON command-line interface for the macOS WeRead exporter."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait
import json
from pathlib import Path
import plistlib
import re
import subprocess
import sys

import worker
from pdf_export import MAC_FORMATS

BUNDLE_ID = 'io.github.alexkwok213.WeReadExporter'
COUNTS = ('exported', 'skipped', 'not_ready', 'not_found', 'failed', 'cancelled')


class UsageError(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def parser():
    root = Parser(description='Export local macOS WeRead books. Results are UTF-8 JSON.')
    root.add_argument('--version', action='version', version='weread-exporter ' + version())
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--state', type=Path, default=worker.SUPPORT / 'state.json')
    common.add_argument('--output', type=Path)
    common.add_argument('--data', type=Path, help='WeRead Data folder containing Library and Documents')
    common.add_argument('--format', choices=MAC_FORMATS, default='epub')
    commands = root.add_subparsers(dest='command', required=True)
    status = commands.add_parser('status', parents=[common], help='Read existing exports without scanning the cache')
    status.add_argument('--query', default='')
    scan = commands.add_parser('scan', parents=[common], help='Scan local downloads and show book IDs')
    scan.add_argument('--id', action='append')
    scan.add_argument('--query', default='')
    export = commands.add_parser('export', parents=[common], help='Export selected complete downloads')
    selection = export.add_mutually_exclusive_group(required=True)
    selection.add_argument('--id', action='append')
    selection.add_argument('--all', action='store_true')
    export.add_argument('--jobs', type=int, choices=range(1, 9), default=3)
    return root


def version():
    plist = Path(__file__).resolve().parents[1] / 'Info.plist'
    if plist.is_file():
        return plistlib.loads(plist.read_bytes())['CFBundleShortVersionString']
    return '2.10.2'


def saved_preferences():
    result = subprocess.run(['/usr/bin/defaults', 'export', BUNDLE_ID, '-'], capture_output=True)
    return plistlib.loads(result.stdout) if result.returncode == 0 else {}


def emit(payload, code=0):
    print(json.dumps({'schema_version': 1, **payload}, ensure_ascii=False))
    return code


def view(book, fresh):
    status = 'exported' if book['exported'] else 'ready' if book['ready'] else 'not_ready'
    return {'id': book['id'], 'title': book['title'], 'author': book['author'], 'status': status,
            'ready': book['ready'] if fresh else None, 'source_cached': book['source_cached'],
            'exported': book['exported'], 'epub': book['epub'], 'path': book['export_path'],
            'cached_at': book.get('cached_at'), 'exported_at': book.get('exported_at'),
            'downloaded_files': book['downloaded'], 'expected_files': book['expected'],
            'shelf_group': book.get('shelf_group'),
            'error': book['status'] if status == 'not_ready' else '', 'warning': book.get('warning', '')}


def export_batch(args, books, identities, output, data):
    results = []
    pending = []
    for identity in sorted((identities or set()) - {book['id'] for book in books}):
        results.append({'id': identity, 'status': 'not_found', 'error': '未找到本机下载或已有导出'})
    for book in books:
        if book['exported']:
            results.append({'id': book['id'], 'title': book['title'], 'status': 'skipped',
                            'epub': book['epub'], 'path': book['export_path'], 'warning': book.get('warning', '')})
        elif book['ready']:
            pending.append(book)
        elif identities is not None:
            results.append({'id': book['id'], 'title': book['title'], 'status': 'not_ready', 'error': book['status']})

    pool = ThreadPoolExecutor(max_workers=args.jobs)
    cache = args.state.parent / 'images'
    seed = Path(worker.__file__).parent / 'image_seed'
    futures = {}
    interrupted = False
    try:
        for book in pending:
            future = pool.submit(worker.export_one, book['id'], output, args.state, cache, seed, args.format, data)
            futures[future] = book
        wait(futures)
    except KeyboardInterrupt:
        interrupted = True
    finally:
        pool.shutdown(wait=True, cancel_futures=True)

    submitted = {book['id'] for book in futures.values()}
    for book in pending:
        if book['id'] not in submitted:
            results.append({'id': book['id'], 'title': book['title'], 'status': 'cancelled'})
    for future, book in futures.items():
        result = {'id': book['id'], 'title': book['title']}
        if future.cancelled():
            result['status'] = 'cancelled'
        else:
            try:
                response = future.result()
                record = response['result']
                result.update(status='skipped' if response['skipped'] else 'exported', epub=record['epub'],
                              path=record.get('export_path') or record['epub'], warning=record.get('warning', ''))
            except Exception as exc:
                result.update(status='failed', error=str(exc) or type(exc).__name__)
        results.append(result)
    counts = {status: sum(result['status'] == status for result in results) for status in COUNTS}
    ok = not interrupted and not any(counts[status] for status in COUNTS[2:])
    return {'ok': ok, 'counts': counts, 'results': sorted(results, key=lambda result: result['id'])}, (
        130 if interrupted else 0 if ok else 1)


def run(args, output, data, identities):
    state = worker.state_load(args.state)
    common = {'command': args.command, 'output': str(output), 'output_format': args.format}
    fresh = args.command != 'status'
    warnings = []
    if fresh:
        print('正在扫描本机下载…', file=sys.stderr)
        books = worker.scan_books(output, state, args.format, identities, data, warnings)
    else:
        books = list(worker.history_books(output, state, args.format))
    if args.command == 'export':
        payload, code = export_batch(args, books, identities, output, data)
        if warnings and code == 0:
            payload['ok'], code = False, 1
        return emit({**common, **payload, 'warnings': warnings}, code)

    terms = args.query.casefold().split()
    books = [view(book, fresh) for book in books
             if all(term in (book['title'] + ' ' + book['author']).casefold() for term in terms)]
    books.sort(key=lambda book: (book['title'], book['id']))
    if not fresh:
        try:
            with worker.writer_session(args.state):
                common['busy'] = False
        except worker.BusyError:
            common['busy'] = True
    return emit({'ok': True, **common, 'scope': 'local-cache' if fresh else 'history',
                 'books': books, 'count': len(books), 'warnings': warnings})


def main(argv=None):
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    try:
        args = parser().parse_args(argv)
        args.state = args.state.expanduser().resolve()
        identities = set(getattr(args, 'id', None) or ()) or None
        if identities and any(not re.fullmatch(r'[0-9]+:[0-9]+', identity) for identity in identities):
            raise UsageError('--id 应为 scan 返回的账号数字:书籍数字')
        prefs = saved_preferences() if args.state == worker.SUPPORT / 'state.json' else {}
        output = (args.output or Path(prefs.get('outputDirectory') or worker.DEFAULT_OUTPUT)).expanduser().resolve()
        data = args.data or prefs.get('cacheDataDirectory')
        data = Path(data).expanduser().resolve() if data else None
        if args.command == 'export':
            with worker.writer_session(args.state):
                return run(args, output, data, identities)
        return run(args, output, data, identities)
    except UsageError as exc:
        return emit({'ok': False, 'kind': 'usage', 'error': str(exc)}, 2)
    except worker.BusyError as exc:
        return emit({'ok': False, 'kind': 'busy', 'error': str(exc)}, 3)
    except KeyboardInterrupt:
        return emit({'ok': False, 'kind': 'cancelled', 'error': '操作已取消'}, 130)
    except PermissionError:
        return emit({'ok': False, 'kind': 'permission', 'error': '请为运行命令的终端授权完全磁盘访问权限'}, 1)
    except Exception as exc:
        return emit({'ok': False, 'kind': 'cache' if isinstance(exc, worker.ExportError) else 'runtime',
                     'error': str(exc)}, 1)


if __name__ == '__main__':
    sys.exit(main())
