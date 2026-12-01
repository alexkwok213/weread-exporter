"""Local WeRead cache discovery and export. No account credentials or AI."""
import argparse
from contextlib import closing
import hashlib
import json
import os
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
from platform_compat import default_support_dir, file_lock, IS_WINDOWS


def _default_data():
    configured = os.environ.get('WEREAD_CACHE_ROOT')
    if configured:
        return Path(configured)
    if IS_WINDOWS:
        # Native Windows builds are not shipped yet; this is the folder where a
        # Mac-format cache can be placed or symlinked for export on Windows.
        return Path.home() / 'WeReadCache'
    return Path.home() / 'Library/Containers/com.tencent.weread/Data'


DATA = _default_data()
SUPPORT = Path(default_support_dir())
MODE = 'mac'          # 'mac' or 'android'
ANDROID_ROOT = None   # extracted Android account directory

class ExportError(Exception):
    pass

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

def snapshot_query(account, data=None):
    source=(data or DATA) / 'Documents' / ('WeReadDB_'+account+'.db')
    if not source.is_file():raise ExportError('找不到微信读书目录数据库')
    with tempfile.TemporaryDirectory(prefix='weread-catalog-') as tmp:
        target=Path(tmp)/source.name
        tracked=[source,Path(str(source)+'-wal')]
        for attempt in range(3):
            before=[(p.stat().st_size,p.stat().st_mtime_ns) if p.exists() else None for p in tracked]
            for p in tracked:
                dest=Path(tmp)/p.name
                if p.exists():shutil.copyfile(p,dest)
                elif dest.exists():dest.unlink()
            after=[(p.stat().st_size,p.stat().st_mtime_ns) if p.exists() else None for p in tracked]
            if before==after:break
        else:raise ExportError('微信读书正在更新目录，请稍后重试')
        with closing(sqlite3.connect(target)) as db:
            db.execute('pragma query_only=on')
            books=db.execute('select bookId,title,author,isbn,publisher,chapterSize,format from WRBook').fetchall()
            columns={row[1] for row in db.execute('pragma table_info(WRChapter)')}
            uid='chapterUid' if 'chapterUid' in columns else 'NULL'
            chapters=db.execute('select bookId,chapterIdx,title,indentLevel,relativePath,relativePaths,'+uid+' from WRChapter order by chapterIdx').fetchall()
        return books,chapters

def android_chapter_paths(files):
    """Map a Chapter.files blob onto paths under the book's 0/ folder.

    EPUB-flavoured Android packages keep chapters in subfolders
    (Text/cover.xhtml), so nesting is normal; only absolute paths and parent
    traversal are dropped.
    """
    paths = []
    for name in files or []:
        if not isinstance(name, str):
            continue
        raw = name.strip()
        # Absolute paths and remote sources are never legitimate here, and
        # matching read_paths keeps both layouts equally strict.
        if not raw or raw.startswith('/') or '://' in raw:
            continue
        relative = raw.replace('\\', '/')
        if '..' in relative.split('/'):
            continue
        paths.append('0/' + relative)
    return paths


def android_discover(root=None):
    """Discover books in a read-only extracted Android WeRead account cache.

    Android WeRead stores downloaded EPUB chapters as plaintext XHTML in
    books/<bookId>/0/. The catalogue lives in WRReader, and Chapter.files
    maps chapter indexes to those XHTML files. The segmented .res/.st files
    are NOT needed for EPUB export.
    """
    root = Path(root or ANDROID_ROOT)
    database = root / 'WRReader'
    books_root = root / 'books'
    if not database.is_file():
        raise PermissionError('找不到 Android 微信读书目录数据库：'+str(database))
    if not books_root.is_dir():
        raise PermissionError('找不到 Android 微信读书书籍目录：'+str(books_root))
    # Opening read-only avoids creating WAL/SHM files in an extracted cache.
    db = sqlite3.connect('file:' + str(database).replace('\\', '/') + '?mode=ro', uri=True)
    try:
        book_columns = {row[1] for row in db.execute('pragma table_info(Book)')}
        chapter_columns = {row[1] for row in db.execute('pragma table_info(Chapter)')}
        rows = db.execute('select bookId,title,author,isbn,publisher,chapterSize,format from Book').fetchall()
        chapters = db.execute('select bookId,chapterIdx,title,level,files from Chapter order by chapterIdx').fetchall()
    finally:
        db.close()
    result = []
    for bid, title, author, isbn, publisher, chapter_size, book_format in rows:
        # The shelf table keeps a placeholder row with an empty bookId; joining
        # it with books_root would point at the books folder itself.
        if not str(bid or '').strip():
            continue
        folder = books_root / str(bid)
        item = {'id': str(root.name) + ':' + str(bid), 'book_id': str(bid),
                'account': str(root.name), 'title': title or '书籍 '+str(bid),
                'author': author or '', 'root': str(books_root), 'ready': False,
                'status': '等待目录下载', 'downloaded': 0, 'expected': 0, 'fingerprint': ''}
        if not folder.is_dir():
            # The catalogue lists the whole shelf; only downloaded books get a
            # folder, so say so instead of blaming the file format.
            item['status'] = '未下载到本机'
            result.append(item)
            continue
        if book_format not in ('epub', 'txt'):
            item['status'] = '暂不支持此书格式：' + str(book_format or '未知')
            result.append(item)
            continue
        chapter_list = []
        for chapter_bid, index, chapter_title, level, files_blob in chapters:
            if str(chapter_bid) != str(bid):
                continue
            try:
                files = json.loads(files_blob or '[]')
            except ValueError:
                files = []
            if not isinstance(files, list):
                files = []
            paths = android_chapter_paths(files)
            chapter_list.append({'index': index, 'title': chapter_title or '未命名章节',
                                 'level': max(1, level or 1), 'paths': paths})
        metadata = {'title': item['title'], 'author': item['author'],
                    'isbn': isbn or '', 'publisher': publisher or '', 'chapters': chapter_list}
        item['metadata'] = metadata
        expected = {p for chapter in chapter_list for p in chapter['paths']}
        item['expected'] = len(expected)
        item['downloaded'] = sum(1 for p in expected if (folder / p).is_file())
        try:
            if not chapter_list:
                raise ExportError('等待完整目录下载')
            if chapter_size and len(chapter_list) < chapter_size:
                raise ExportError('等待完整目录下载')
            if not expected:
                # Only a catalogue that names no file at all is the segmented
                # flavour; an EPUB whose chapters are simply absent must say
                # "not downloaded" instead of blaming the format.
                if not any(chapter['paths'] for chapter in chapter_list):
                    raise ExportError('目录里没有正文文件（疑似分段格式）')
                has_assets = (folder / '0').is_dir()
                raise ExportError('正文未下载' if has_assets else '未下载到本机')
            if item['downloaded'] != len(expected):
                raise ExportError('正文下载未完成（'+str(item['downloaded'])+'/'+str(len(expected))+'）')
            digest = hashlib.sha256(json.dumps(metadata, ensure_ascii=False, sort_keys=True).encode())
            source_files = [folder / p for p in sorted(expected)]
            source_files += sorted((folder / '0').glob('*.css'))
            for path in source_files:
                if path.is_file():
                    stat = path.stat()
                    digest.update(str(path.relative_to(folder).as_posix()).encode())
                    digest.update(str((stat.st_size, stat.st_mtime_ns)).encode())
            item['fingerprint'] = digest.hexdigest()
            item['ready'] = True
            item['status'] = '下载完成，可导出'
        except ExportError as error:
            item['status'] = str(error)
        result.append(item)
    return result


def discover(data=None):
    if MODE == 'android':
        return android_discover(ANDROID_ROOT)
    data=data or DATA
    library=data/'Library'
    if not library.is_dir():
        raise PermissionError('找不到微信读书缓存目录：'+str(library)+
                              '（根目录存在：'+str(data.is_dir())+'）')
    # Explicit directory read lets TCC denials reach the UI instead of showing an empty list.
    accounts=[p for p in library.iterdir() if p.is_dir() and p.name.isdigit() and (p/'Books').is_dir()]
    result=[]
    for account in accounts:
        bookdirs={p.name:p for p in (account/'Books').iterdir() if p.is_dir() and p.name.isdigit()}
        if not bookdirs:continue
        books,allchapters=snapshot_query(account.name, data)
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
            try:
                if not row:raise ExportError('等待目录下载')
                if row[6] not in ('epub','txt'):raise ExportError('暂不支持此书格式：'+str(row[6]))
                ch=chapters.get(bid,[])
                metadata={'title':title,'author':row[2] or '', 'isbn':row[3] or '', 'publisher':row[4] or '', 'chapters':ch}
                if row[6]=='txt':metadata['format']='txt'
                item['metadata']=metadata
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
            except ExportError as error:item['status']=str(error)
            result.append(item)
    return result

def state_load(path):
    if not path.exists():return {}
    return json.loads(path.read_text(encoding='utf-8'))

def state_key(item,output):return item['id']+'|'+str(output)

def annotate(items,output,state):
    for item in items:
        item['source_cached']=True
        saved=state.get(state_key(item,output),{})
        path=Path(saved.get('epub','/nonexistent-weread-export'))
        item['exported']=item['fingerprint']==saved.get('fingerprint') and path.is_file()
        item['epub']=str(path) if item['exported'] else ''
        if item['exported']:item['status']='已导出'
    return items

def scan_books(output,state):
    items=annotate(list(discover()),output,state)
    current={item['id'] for item in items}
    for key,saved in state.items():
        identity,separator,destination=key.partition('|')
        path=Path(saved.get('epub','/nonexistent-weread-export'))
        if not separator or destination!=str(output) or identity in current or not path.is_file():
            continue
        items.append({'id':identity,'book_id':saved.get('book_id',identity.split(':')[-1]),
            'title':saved['title'],'author':saved.get('author',''),'ready':False,
            'status':'原缓存已移除，EPUB 已保留','downloaded':0,
            'expected':saved.get('cached_xhtml_files',0),'fingerprint':saved.get('fingerprint',''),
            'exported':True,'epub':str(path),'source_cached':False})
        current.add(identity)
    return items

def export_one(identity,output,statefile,cache,seed):
    locks=statefile.parent/'locks';locks.mkdir(parents=True,exist_ok=True)
    digest=hashlib.sha256(identity.encode()).hexdigest()
    with file_lock(locks/(digest+'.lock')):
        return _export_one(identity,output,statefile,cache,seed)

def _export_one(identity,output,statefile,cache,seed):
    items=discover();item=next((i for i in items if i['id']==identity),None)
    if not item:raise ExportError('这本书已不在本机缓存中')
    if not item['ready']:raise ExportError(item['status'])
    state=state_load(statefile)
    annotate([item],output,state)
    if item['exported']:return {'skipped':True,'result':state[state_key(item,output)]}
    if seed.is_dir():
        for folder in seed.iterdir():
            if folder.is_dir():
                dest=cache/folder.name;dest.mkdir(parents=True,exist_ok=True)
                for p in folder.iterdir():
                    if p.is_file() and not (dest/p.name).exists():core.write_image_cache(dest/p.name,p.read_bytes())
    core.BOOKS={item['book_id']:item['metadata']}
    result=core.export_book(item['book_id'],Path(item['root']),output,cache,True)
    after=next((i for i in discover() if i['id']==identity),None)
    if not after or after['fingerprint']!=item['fingerprint']:
        Path(result['epub']).unlink()
        raise ExportError('下载内容发生变化，已取消本次导出，稍后将重试')
    result['fingerprint']=item['fingerprint'];result['exported_at']=time.time()
    with file_lock(statefile.parent/'export.lock'):
        state=state_load(statefile)
        state[state_key(item,output)]=result
        temp=statefile.with_suffix('.tmp');temp.write_text(json.dumps(state,ensure_ascii=False,indent=2));temp.replace(statefile)
    return {'skipped':False,'result':result}

def android_probe():
    """Read-only detection of the Androws Android WeRead installation on Windows."""
    result={'installed':False,'vhd':'','supported':False,
            'hint':'当前导出核心仅支持 Mac 版缓存目录结构。'}
    if not IS_WINDOWS:
        return result
    candidates=[Path(os.environ['ANDROWS_DATA_VHD'])] if os.environ.get('ANDROWS_DATA_VHD') else []
    for drive in ('C','D','E'):
        for prefix in ('Program Files','Program Files (x86)'):
            candidates.append(Path(drive+':/')/prefix/'Tencent/Androws/Image/data.vhd')
    for candidate in candidates:
        if candidate.is_file():
            result.update({'installed':True,'vhd':str(candidate),
                'hint':'检测到应用宝 Androws 安卓版微信读书。其 data.vhd 为 ext4 虚拟机磁盘，'
                       '章节为分段加密格式，暂不能直接导出 EPUB；可用 scripts/extract_android_cache.py '
                       '只读提取缓存用于分析。'})
            break
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['scan','export','probe'])
    parser.add_argument('--id');parser.add_argument('--output',type=Path,default=Path.home()/'Downloads/微信读书导出')
    parser.add_argument('--state',type=Path,default=SUPPORT/'state.json')
    parser.add_argument('--cache',type=Path,default=SUPPORT/'images')
    parser.add_argument('--seed',type=Path,default=Path(__file__).parent/'image_seed')
    parser.add_argument('--cache-root',type=Path,help='Mac 格式微信读书缓存根目录（含 Library/Documents）')
    parser.add_argument('--android-root',type=Path,help='Android 微信读书账号缓存目录（含 WRReader/books）')
    args=parser.parse_args()
    global DATA, MODE, ANDROID_ROOT
    if args.cache_root:
        DATA=args.cache_root.resolve()
    if args.android_root:
        MODE='android'
        ANDROID_ROOT=args.android_root.resolve()
    output=args.output.resolve()
    try:
        if args.action=='probe':
            response={'android':android_probe(),'cache_root':str(DATA),'mode':MODE,
                      'android_root':str(ANDROID_ROOT or '')}
        elif args.action=='scan':response={'books':scan_books(output,state_load(args.state))}
        else:
            response=export_one(args.id,output,args.state,args.cache,args.seed)
        print(json.dumps({'ok':True,**response},ensure_ascii=False))
    except PermissionError:
        if IS_WINDOWS:
            message=('无法读取缓存目录：'+str(DATA)+'。请确认该目录存在、包含 Library/Documents，'
                     '且当前账号有读取权限。')
        else:
            message=('需要允许“微信读书导出助手”读取微信读书缓存。请在系统设置 → 隐私与安全性 → '
                     '完全磁盘访问权限中添加此应用，然后退出并重新打开。')
        print(json.dumps({'ok':False,'kind':'permission','error':message},ensure_ascii=False))
    except subprocess.CalledProcessError:
        print(json.dumps({'ok':False,'kind':'network','error':'配图下载失败，尚未保存 EPUB。请检查网络后重试。自动模式会稍后再次尝试。'},ensure_ascii=False))
    except (UnicodeDecodeError, ValueError, ParseError) as error:
        print(json.dumps({'ok':False,'kind':'format','error':'缓存未下载完成，或加密／文件格式暂不支持：'+str(error)},ensure_ascii=False))
    except sqlite3.DatabaseError:
        print(json.dumps({'ok':False,'kind':'catalog','error':'暂时无法读取微信读书目录，请稍后重试。'},ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'ok':False,'kind':'export','error':str(error)},ensure_ascii=False))

if __name__=='__main__':main()
