"""Local WeRead cache discovery and export. No account credentials or AI."""
import argparse
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
from pathlib import Path, PurePosixPath
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
from xml.etree.ElementTree import ParseError
import export_core as core
from pdf_export import MAC_FORMATS
from text_export import existing_export

DATA = Path.home() / 'Library/Containers/com.tencent.weread/Data'
SUPPORT = Path.home() / 'Library/Application Support/WeReadExporter'
DEFAULT_OUTPUT = Path.home() / 'Downloads/微信读书导出'

class ExportError(Exception):
    pass


class BusyError(ExportError):
    pass


@contextmanager
def writer_session(statefile, shared=False):
    statefile.parent.mkdir(parents=True, exist_ok=True)
    with (statefile.parent / (statefile.name + '.writer.lock')).open('a') as lock:
        try:
            fcntl.flock(lock, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise BusyError('桌面助手或命令行正在导出，请稍后重试') from exc
        yield

def read_paths(blob, fallback):
    paths=[]
    if blob:
        archive=plistlib.loads(blob)
        objects=archive.get('$objects',[])
        root=archive.get('$top',{}).get('root')
        if isinstance(root,plistlib.UID):
            node=objects[root.data]
            paths=[objects[p.data] for p in node.get('NS.objects',[]) if isinstance(p,plistlib.UID)]
    if not paths and fallback:paths=[fallback]
    result=[]
    for path in paths:
        if not isinstance(path,str):raise ExportError('目录路径格式不支持')
        url=urllib.parse.urlsplit(path)
        decoded=urllib.parse.unquote(url.path)
        p=PurePosixPath(decoded)
        if url.scheme or url.netloc or p.is_absolute() or '..' in p.parts or not (decoded.startswith('Text/') or len(p.parts)==1) or p.suffix.lower() not in ('.xhtml','.html'):
            raise ExportError('目录包含不支持的文件路径')
        result.append(decoded+('#'+url.fragment if url.fragment else ''))
    return result

def file_stamp(path):
    try:
        stat = path.stat()
        return stat.st_ino, stat.st_size, stat.st_mtime_ns
    except FileNotFoundError:
        return None


def snapshot_query(account, data=None, book_ids=None):
    source = (data or DATA) / 'Documents' / ('WeReadDB_' + account + '.db')
    tracked = [source, Path(str(source) + '-wal')]
    with tempfile.TemporaryDirectory(prefix='weread-catalog-') as tmp:
        target = Path(tmp) / source.name
        for attempt in range(3):
            before = [file_stamp(p) for p in tracked]
            try:
                if before[0] is None:
                    raise FileNotFoundError(source)
                for path, stamp in zip(tracked, before):
                    dest = Path(tmp) / path.name
                    if stamp is not None:
                        shutil.copyfile(path, dest)
                    else:
                        dest.unlink(missing_ok=True)
                if before == [file_stamp(p) for p in tracked]:
                    with closing(sqlite3.connect(target)) as db:
                        db.execute('pragma query_only=on')
                        # Bound parameters keep the targeted path independent of the rest of the library.
                        ids = sorted(book_ids) if book_ids and len(book_ids) <= 500 else []
                        where = ' where bookId in (' + ','.join('?' for _ in ids) + ')' if ids else ''
                        book_columns = {row[1] for row in db.execute('pragma table_info(WRBook)')}
                        cover = 'coverUrl' if 'coverUrl' in book_columns else 'NULL'
                        archive_columns = {row[1] for row in db.execute('pragma table_info(WRArchive)')}
                        has_groups = 'archive' in book_columns and {'archiveId', 'name'} <= archive_columns
                        archive = 'archive' if has_groups else 'NULL'
                        books = db.execute('select bookId,title,author,isbn,publisher,chapterSize,format,'
                                           + cover + ',' + archive + ' from WRBook' + where, ids).fetchall()
                        groups = dict(db.execute('select archiveId,name from WRArchive')) if has_groups else {}
                        columns = {row[1] for row in db.execute('pragma table_info(WRChapter)')}
                        uid = 'chapterUid' if 'chapterUid' in columns else 'NULL'
                        chapters = db.execute('select bookId,chapterIdx,title,indentLevel,relativePath,relativePaths,'
                                              + uid + ' from WRChapter' + where + ' order by chapterIdx', ids).fetchall()
                    return books, chapters, groups
            except (FileNotFoundError, sqlite3.DatabaseError):
                if attempt == 2:
                    raise
            time.sleep(0.05)
    raise ExportError('微信读书正在更新目录，请稍后重试')


def discover(identities=None, data=None, warnings=None):
    library = (data or DATA) / 'Library'
    # An explicit read lets TCC denials reach the UI.
    try:
        accounts = [p for p in library.iterdir() if p.name.isascii() and p.name.isdigit()]
    except FileNotFoundError:
        if data is not None:
            raise ExportError('请选择包含 Library 和 Documents 的微信读书 Data 文件夹')
        return []
    targets = {}
    for identity in identities or ():
        account, _, book_id = identity.partition(':')
        targets.setdefault(account, set()).add(book_id)
    result=[]
    for account in accounts:
        if identities is not None and account.name not in targets:
            continue
        root = account / 'Books'
        try:
            folders = ((root / bid for bid in targets[account.name]) if identities is not None else root.iterdir())
            bookdirs = {p.name:p for p in folders if p.name.isascii() and p.name.isdigit() and p.is_dir()}
        except (FileNotFoundError, NotADirectoryError):
            continue
        if not bookdirs:
            continue
        try:
            books, allchapters, groups = snapshot_query(account.name, data, bookdirs if identities is not None else None)
        except (ExportError, FileNotFoundError, sqlite3.DatabaseError):
            if warnings is None:
                raise
            message = '部分微信读书目录暂时无法读取，稍后重试会自动更新。'
            if message not in warnings:
                warnings.append(message)
            continue
        catalog={row[0]:row for row in books}
        chapters={}
        for bid,index,title,level,fallback,blob,uid in allchapters:
            if bid in bookdirs:
                is_txt=bid in catalog and catalog[bid][6]=='txt'
                source=None
                if is_txt:
                    paths=['Text/chapter-'+str(index)+'.xhtml'] if isinstance(uid,int) and uid>=0 else []
                    if paths:source=bid+'_'+str(uid)+'_o'
                else:
                    try:paths=read_paths(blob,fallback)
                    except Exception:paths=[]
                chapter={'index':index,'title':title or '未命名章节','level':max(1,level or 1),'paths':paths}
                if source:chapter['source']=source
                chapters.setdefault(bid,[]).append(chapter)
        for bid,folder in sorted(bookdirs.items()):
            row=catalog.get(bid)
            title=row[1] if row else '书籍 '+bid
            item={'id':account.name+':'+bid,'book_id':bid,'account':account.name,'title':title,'author':row[2] or '' if row else '', 'root':str(account/'Books'),'ready':False,'status':'等待目录下载','downloaded':0,'expected':0,'fingerprint':''}
            # WRBook.archive records membership even when WRArchive.bookIds is empty or stale.
            group_name = groups.get(row[8]) if row else None
            if isinstance(group_name, str) and group_name.strip():
                item['shelf_group'] = {'id': account.name + ':' + str(row[8]), 'name': group_name}
            try:
                if not row:raise ExportError('等待目录下载')
                if row[6] not in ('epub','txt'):raise ExportError('暂不支持此书格式：'+str(row[6]))
                ch=chapters.get(bid,[])
                metadata={'title':title,'author':row[2] or '', 'isbn':row[3] or '', 'publisher':row[4] or '', 'chapters':ch}
                if row[6]=='txt':metadata['format']='txt'
                item['metadata']=metadata
                stat = folder.stat()
                item['cached_at'] = getattr(stat, 'st_birthtime', stat.st_mtime)
                expected={p.split('#',1)[0] for c in ch for p in c['paths']}
                if row[6]=='txt':
                    actual={c['paths'][0] for c in ch if c['paths'] and (folder/c['source']).is_file()}
                    source_files=[folder/c['source'] for c in ch if c.get('source')]
                else:
                    actual=core.chapter_files(folder)
                    source_files=[folder/x for x in expected]
                item['downloaded']=len(actual & expected);item['expected']=len(expected)
                if not ch or any(not c['paths'] for c in ch) or (row[5] and len(ch)<row[5]):raise ExportError('等待完整目录下载')
                if expected!=actual:raise ExportError('正文下载未完成（'+str(item['downloaded'])+'/'+str(len(expected))+'）')
                h=hashlib.sha256(json.dumps(metadata,ensure_ascii=False,sort_keys=True).encode())
                for p in sorted(source_files+list((folder/'Styles').glob('*.css'))+list((folder/'css').glob('*.css'))+list((folder/'wereadstyle').glob('*.css'))+core.image_files(folder)):
                    if p.is_file():
                        stat=p.stat();h.update(str(p.relative_to(folder)).encode());h.update(str((stat.st_size,stat.st_mtime_ns)).encode())
                        if not stat.st_size:raise ExportError('正在下载正文文件')
                item['fingerprint']=h.hexdigest();item['ready']=True;item['status']='下载完成，可导出'
                # Cover metadata is optional and must not invalidate existing EPUB history on upgrade.
                if row[7]:
                    metadata['cover_url'] = row[7]
            except ExportError as error:item['status']=str(error)
            except FileNotFoundError:item['status']='微信读书正在更新下载，稍后重试'
            result.append(item)
    return result

def state_load(path):
    if not path.exists():return {}
    return json.loads(path.read_text(encoding='utf-8'))

def state_key(item, output, output_format='epub'):
    prefix = '' if output_format == 'epub' else output_format + '|'
    return prefix + item['id'] + '|' + str(output)

def annotate(items, output, state, output_format='epub'):
    for item in items:
        item['source_cached']=True
        saved = state.get(state_key(item, output, output_format), {})
        path = existing_export(saved) if item['fingerprint'] == saved.get('fingerprint') else ''
        item['exported'] = bool(path)
        item['epub'] = path if output_format == 'epub' else ''
        item['export_path'] = path
        if path:
            item['warning'] = saved.get('warning', '')
            item['status'] = item['warning'] or '已导出'
            item['exported_at'] = saved.get('exported_at')
    return items


def history_books(output, state, output_format='epub', identities=None, *, scanned=False):
    prefix = '' if output_format == 'epub' else output_format + '|'
    for key, saved in state.items():
        if not key.startswith(prefix):
            continue
        identity, separator, destination = key[len(prefix):].partition('|')
        if not separator or destination != str(output) or (identities is not None and identity not in identities):
            continue
        path = existing_export(saved)
        if not path:
            continue
        warning = saved.get('warning', '')
        yield {'id':identity,'book_id':saved.get('book_id',identity.split(':')[-1]),
            'title':saved['title'],'author':saved.get('author',''),'ready':False,
            'status':warning or ('原缓存已移除，导出文件已保留' if scanned else '已导出'), 'warning':warning,
            'downloaded':0,'expected':saved.get('cached_xhtml_files',0),'fingerprint':saved.get('fingerprint',''),
            'exported':True,'epub':path if output_format == 'epub' else '',
            'export_path':path, 'source_cached':False if scanned else None,
            'cached_at':saved.get('cached_at'), 'exported_at':saved.get('exported_at')}


def scan_books(output, state, output_format='epub', identities=None, data=None, warnings=None):
    items = annotate(list(discover(identities, data, warnings)), output, state, output_format)
    current = {item['id'] for item in items}
    items.extend(item for item in history_books(output, state, output_format, identities, scanned=not warnings)
                 if item['id'] not in current)
    return items


def export_one(identity, output, statefile, cache, seed, output_format='epub', data=None):
    locks=statefile.parent/'locks';locks.mkdir(parents=True,exist_ok=True)
    digest=hashlib.sha256(identity.encode()).hexdigest()
    with (locks/(digest+'.lock')).open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return _export_one(identity, output, statefile, cache, seed, output_format, data)

def _export_one(identity, output, statefile, cache, seed, output_format, data):
    items=discover({identity}, data);item=next((i for i in items if i['id']==identity),None)
    if not item:raise ExportError('这本书已不在本机缓存中')
    if not item['ready']:raise ExportError(item['status'])
    state=state_load(statefile)
    key = state_key(item, output, output_format)
    annotate([item], output, state, output_format)
    if item['exported']:return {'skipped':True,'result':state[key]}
    if output_format != 'txt' and seed.is_dir():
        for folder in seed.iterdir():
            if folder.is_dir():
                dest=cache/folder.name;dest.mkdir(parents=True,exist_ok=True)
                for p in folder.iterdir():
                    if p.is_file() and not (dest/p.name).exists():core.write_image_cache(dest/p.name,p.read_bytes())
    result = core.export_book(item['book_id'], Path(item['root']), output, cache, True, output_format,
                              metadata=item['metadata'])
    try:
        after = next(iter(discover({identity}, data)), None)
        if not after or after['fingerprint'] != item['fingerprint']:
            raise ExportError('下载内容发生变化，已取消本次导出，稍后将重试')
        result.update(fingerprint=item['fingerprint'], exported_at=time.time(), cached_at=item.get('cached_at'))
        with (statefile.parent / 'export.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = state_load(statefile)
            state[key] = result
            temp = statefile.with_suffix('.tmp')
            temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(statefile)
    except Exception:
        path = Path(result.get('export_path') or result['epub'])
        if output_format == 'markdown':
            folder = path.parent
            if not folder.is_symlink() and folder.resolve().parent == output.resolve():
                shutil.rmtree(folder)
        else:
            path.unlink(missing_ok=True)
        raise
    return {'skipped':False,'result':result}

def public_book(item):
    return {key: value for key, value in item.items() if key not in ('root', 'account', 'metadata')}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['history','scan','export'])
    parser.add_argument('--id');parser.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--format', choices=MAC_FORMATS, default='epub')
    parser.add_argument('--state',type=Path,default=SUPPORT/'state.json')
    parser.add_argument('--cache',type=Path,default=SUPPORT/'images')
    parser.add_argument('--seed',type=Path,default=Path(__file__).parent/'image_seed')
    parser.add_argument('--data', type=Path)
    args=parser.parse_args()
    output=args.output.resolve()
    try:
        if args.action == 'history':
            response = {'books': list(history_books(output, state_load(args.state), args.format))}
        elif args.action == 'scan':
            warnings = []
            books = scan_books(output, state_load(args.state), args.format, data=args.data, warnings=warnings)
            response = {'books': [public_book(book) for book in books], 'warnings': warnings}
        else:
            with writer_session(args.state, shared=True):
                response = export_one(args.id, output, args.state, args.cache, args.seed, args.format, args.data)
        print(json.dumps({'ok':True,**response},ensure_ascii=False))
    except BusyError as error:
        print(json.dumps({'ok':False,'kind':'busy','error':str(error)},ensure_ascii=False))
    except PermissionError:
        print(json.dumps({'ok':False,'kind':'permission','error':'需要允许“微信读书导出助手”读取微信读书缓存。请在系统设置 → 隐私与安全性 → 完全磁盘访问权限中添加此应用，然后退出并重新打开。'},ensure_ascii=False))
    except subprocess.CalledProcessError:
        print(json.dumps({'ok':False,'kind':'network','error':'配图下载失败，尚未保存导出文件。请检查网络后重试。自动模式会稍后再次尝试。'},ensure_ascii=False))
    except (UnicodeDecodeError, ValueError, ParseError) as error:
        print(json.dumps({'ok':False,'kind':'format','error':'缓存未下载完成，或加密／文件格式暂不支持：'+str(error)},ensure_ascii=False))
    except sqlite3.DatabaseError:
        print(json.dumps({'ok':False,'kind':'catalog','error':'暂时无法读取微信读书目录，请稍后重试。'},ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'ok':False,'kind':'export','error':str(error)},ensure_ascii=False))

if __name__=='__main__':main()
