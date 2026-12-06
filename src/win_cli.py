"""JSON command-line interface for local Windows WeRead exports."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import partial
import json
from pathlib import Path
import re
import sqlite3
import sys
from urllib.error import URLError

from text_export import FORMATS, existing_export
from win_library import Book, scan, export, export_with_time
from win_state import BusyError, destination_for, state_path, writer_session, save_state
from win_updates import VERSION as __version__


class UsageError(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def parser():
    root = Parser(description='Export downloaded Windows WeRead books. Results are UTF-8 JSON on stdout.')
    root.add_argument('--version', action='version', version='weread-exporter ' + __version__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--state', type=Path, default=state_path(), help='History file (default: shared with desktop app)')
    common.add_argument('--output', type=Path, help='Output directory for this command; keeps desktop settings unchanged')
    common.add_argument('--format', dest='output_format', choices=FORMATS, default='epub',
                        help='Output format and export history to use (default: epub)')
    commands = root.add_subparsers(dest='command', required=True)
    status = commands.add_parser('status', parents=[common], help='Read existing export history without scanning the cache')
    status.add_argument('--query', default='', help='Filter history by title/author; space-separated terms use AND')
    fresh = commands.add_parser('scan', parents=[common], help='Verify downloaded local books and return their IDs')
    fresh.add_argument('--id', action='append', help='Limit scanning to this ID; may be repeated')
    fresh.add_argument('--query', default='', help='Filter results by title/author')
    publish = commands.add_parser('export', parents=[common], help='Export selected books; reuses valid existing exports')
    selector = publish.add_mutually_exclusive_group(required=True)
    selector.add_argument('--id', action='append', help='Book ID returned by scan/status; may be repeated')
    selector.add_argument('--all', action='store_true', help='Export all complete local books')
    publish.add_argument('--jobs', type=int, choices=range(1, 9), default=3, help='Concurrent exports, 1-8 (default: 3)')
    return root


def emit(payload, code=0):
    print(json.dumps({'schema_version': 1, **payload}, ensure_ascii=False))
    return code


def read_state(path):
    try:
        state = json.loads(path.read_text('utf-8'))
    except FileNotFoundError:
        state = {}
    if not isinstance(state, dict):
        raise ValueError('导出记录必须是 JSON 对象')
    return state


def books_for(history, fresh=None, identities=None, query=''):
    books = {book.id: book for book in (fresh or []) if identities is None or book.id in identities}
    for book in books.values():
        book.set_export('')
    for identity, saved in history.items():
        if identities is not None and identity not in identities:
            continue
        path = existing_export(saved)
        if not path:
            continue
        if identity not in books:
            book = Book(**saved)
            book.source_cached = False
            book.issue = '原缓存未在本次扫描中出现，导出文件已保留' if fresh is not None else ''
            books[identity] = book
        book = books[identity]
        if fresh is None or saved.get('fingerprint') == book.fingerprint:
            book.set_export(path, exported_at=saved.get('exported_at'))
            book.warnings = list(saved.get('warnings', []))
    terms = query.casefold().split()
    return sorted((b for b in books.values() if all(t in (b.title + ' ' + b.author).casefold() for t in terms)),
                  key=lambda b: (b.title, b.id))


def view(book, failures, fresh=True):
    failure = failures.get(book.id, {})
    failed = failure.get('fingerprint') == book.fingerprint
    status = 'exported' if book.exported else 'failed' if failed else 'ready' if book.ready else 'not_ready'
    return {'id': book.id, 'title': book.title, 'author': book.author, 'format': book.format,
            'status': status, 'ready': book.ready if fresh else None, 'exported': book.exported,
            'source_cached': book.source_cached if fresh else None, 'downloaded_files': book.downloaded,
            'expected_files': book.expected, 'epub': book.epub, 'path': book.output_file, 'warnings': book.warnings,
            'error': failure.get('message', '') if failed and not book.exported else book.issue}


def run(args):
    identities = set(args.id) if getattr(args, 'id', None) else None
    if identities and any(not re.fullmatch(r'[0-9]+:[\w-]+', identity) for identity in identities):
        raise UsageError('--id must be an ID returned by scan, for example 12345678:100001')
    state = read_state(args.state)
    settings = state.get('settings', {})
    output = (args.output or Path(settings.get('output', str(Path.home() / 'Downloads/微信读书导出')))).expanduser().resolve()
    output_format = args.output_format
    destination = destination_for(state, output, output_format)
    history, failures = destination['exports'], destination['failures']
    if args.command == 'status':
        books = books_for(history, query=args.query)
        try:
            with writer_session(args.state):
                busy = False
        except BusyError:
            busy = True
        return emit({'ok': True, 'command': 'status', 'scope': 'history', 'busy': busy,
                     'output': str(output), 'output_format': output_format,
                     'books': [view(b, failures, fresh=False) for b in books],
                     'count': len(books)})
    print('Scanning local WeRead cache; large libraries can take several minutes...', file=sys.stderr, flush=True)
    cache_path = settings.get('cache_path')
    source_options = {'cache_path': Path(cache_path)} if isinstance(cache_path, str) and cache_path else {}
    books = books_for(history, scan(identities, **source_options), identities, getattr(args, 'query', ''))
    if args.command == 'scan':
        return emit({'ok': True, 'command': 'scan', 'scope': 'local-cache', 'output': str(output),
                     'output_format': output_format, 'books': [view(b, failures) for b in books], 'count': len(books)})
    results, pending = [], []
    for identity in sorted((identities or set()) - {b.id for b in books}):
        results.append({'id': identity, 'status': 'not_found', 'error': '本机未找到此书籍或已有导出文件'})
    for book in books:
        if book.exported:
            results.append({'id': book.id, 'title': book.title, 'status': 'skipped', 'epub': book.epub,
                            'path': book.output_file, 'warnings': book.warnings})
        elif not book.ready:
            results.append({'id': book.id, 'title': book.title, 'status': 'not_ready', 'error': book.issue})
        else:
            pending.append(book)
    pool = ThreadPoolExecutor(max_workers=args.jobs)
    if output_format != 'epub':
        source_options['output_format'] = output_format
    exporter = partial(export, **source_options) if source_options else export
    futures = {pool.submit(export_with_time, exporter, book, output): book for book in pending}
    completed, interrupted = set(), False

    def collect(future):
        book = futures[future]
        completed.add(future)
        try:
            path, exported_at = future.result()
            book.set_export(path, exported_at=exported_at)
            history[book.id] = book.export_record()
            destination['failures'].pop(book.id, None)
            result = {'id': book.id, 'title': book.title, 'status': 'exported', 'epub': book.epub,
                      'path': book.output_file, 'warnings': book.warnings}
        except Exception as exc:
            destination['failures'][book.id] = {'fingerprint': book.fingerprint, 'message': str(exc)}
            result = {'id': book.id, 'title': book.title, 'status': 'failed', 'error': str(exc)}
        results.append(result)
        save_state(args.state, state)
        print(result['status'] + ' ' + book.title, file=sys.stderr, flush=True)

    try:
        for future in as_completed(futures):
            collect(future)
    except KeyboardInterrupt:
        interrupted = True
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    for future, book in futures.items():
        if future in completed:
            continue
        if future.cancelled():
            results.append({'id': book.id, 'title': book.title, 'status': 'cancelled'})
        else:
            collect(future)
    counts = {name: sum(r['status'] == name for r in results) for name in
              ('exported', 'skipped', 'not_ready', 'not_found', 'failed', 'cancelled')}
    ok = not interrupted and not any(counts[k] for k in ('not_ready', 'not_found', 'failed', 'cancelled'))
    return emit({'ok': ok, 'command': 'export', 'output': str(output), 'output_format': output_format, 'counts': counts,
                 'results': sorted(results, key=lambda r: r['id'])}, 130 if interrupted else 0 if ok else 1)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    try:
        args = parser().parse_args(argv)
        if args.command == 'export':
            with writer_session(args.state):
                return run(args)
        return run(args)
    except UsageError as exc:
        return emit({'ok': False, 'kind': 'usage', 'error': str(exc)}, 2)
    except BusyError as exc:
        return emit({'ok': False, 'kind': 'busy', 'error': str(exc)}, 3)
    except KeyboardInterrupt:
        return emit({'ok': False, 'kind': 'cancelled', 'error': '操作已取消'}, 130)
    except Exception as exc:
        kind = ('permission' if isinstance(exc, PermissionError) else 'network' if isinstance(exc, URLError)
                else 'catalogue' if isinstance(exc, sqlite3.DatabaseError) else 'state' if isinstance(exc, json.JSONDecodeError)
                else 'cache' if isinstance(exc, FileNotFoundError) else 'export')
        return emit({'ok': False, 'kind': kind, 'error': str(exc)}, 1)


if __name__ == '__main__':
    sys.exit(main())
