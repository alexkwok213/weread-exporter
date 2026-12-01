"""Windows desktop companion: a local web UI around the portable export worker.

No third-party packages. Run: python src/windows_app.py [--port 8765]
The browser opens automatically; the server only binds to 127.0.0.1.
"""
import argparse
import ctypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser

import worker
from platform_compat import default_support_dir, IS_WINDOWS

CONFIG_PATH = Path(default_support_dir()) / 'windows_config.json'
STATE_PATH = Path(default_support_dir()) / 'state.json'
IMAGE_CACHE = Path(default_support_dir()) / 'images'
EXTRACT_STATUS = Path(default_support_dir()) / 'extract_status.json'
SEARCH_ENDPOINT = 'https://weread.qq.com/web/search/global'
BROWSER_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
LOCK = threading.Lock()


def load_config():
    defaults = {
        'output': str(Path.home() / 'Downloads' / '微信读书导出'),
        'cache_root': str(worker.DATA),
        'android_root': '',
        'auto': True,
        'max_concurrent': 3,
        'androws_launcher': '',
        'extract_python': '',
        'epub_reader': '',
        'open_after_export': False,
    }
    if CONFIG_PATH.is_file():
        try:
            defaults.update(json.loads(CONFIG_PATH.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            pass
    return defaults


def save_config(config):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_PATH.with_suffix('.tmp')
    temp.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(CONFIG_PATH)


CONFIG = load_config()
worker.DATA = Path(CONFIG['cache_root'])


def apply_source_config():
    if CONFIG.get('android_root'):
        worker.MODE = 'android'
        worker.ANDROID_ROOT = Path(CONFIG['android_root'])
    else:
        worker.MODE = 'mac'
        worker.ANDROID_ROOT = None


def snapshot():
    apply_source_config()
    with LOCK:
        output = Path(CONFIG['output']).resolve()
        try:
            books = worker.scan_books(output, worker.state_load(STATE_PATH))
            error = ''
        except Exception as exc:
            books = []
            error = str(exc)
    return {
        'ok': True,
        'books': books,
        'error': error,
        'config': CONFIG,
        'android': worker.android_probe(),
        'reader': find_epub_reader()[1] or system_epub_app(),
        'last_checked': time.strftime('%H:%M:%S'),
    }


def run_export(identity):
    apply_source_config()
    with LOCK:
        output = Path(CONFIG['output']).resolve()
        result = worker.export_one(identity, output, STATE_PATH, IMAGE_CACHE,
                                   Path(__file__).parent / 'image_seed')
    if CONFIG.get('open_after_export') and isinstance(result, dict):
        payload = result.get('result')
        epub = (payload if isinstance(payload, dict) else result).get('epub')
        if epub and Path(epub).is_file():
            try:
                open_epub(Path(epub))
            except OSError:
                pass
    return result


def open_path(path):
    target = Path(path).resolve()
    allowed = [Path(CONFIG['output']).resolve(), Path(CONFIG['cache_root']).resolve()]
    if CONFIG.get('android_root'):
        allowed.append(Path(CONFIG['android_root']).resolve())
    if not any(target == root or root in target.parents for root in allowed):
        raise ValueError('只允许打开导出目录或缓存目录中的文件')
    if not target.exists():
        raise ValueError('路径不存在：' + str(target))
    if target.suffix.lower() == '.epub':
        open_epub(target)
        return
    if IS_WINDOWS:
        os.startfile(str(target))  # noqa: S606 - local user action
    else:
        os.system('open ' + urllib.parse.quote(str(target)))


READER_CACHE = {'checked': 0.0, 'path': None, 'name': ''}
READER_HINTS = ('thorium', 'calibre', 'sumatra', 'neat reader')
READER_FOLDERS = [
    ('Programs/Thorium/Thorium.exe', 'Thorium Reader'),
    ('Programs/Thorium/Thorium Reader.exe', 'Thorium Reader'),
    ('Thorium/Thorium.exe', 'Thorium Reader'),
    ('Thorium/Thorium Reader.exe', 'Thorium Reader'),
    ('Calibre2/ebook-viewer.exe', 'calibre'),
    ('SumatraPDF/SumatraPDF.exe', 'SumatraPDF'),
    ('Programs/SumatraPDF/SumatraPDF.exe', 'SumatraPDF'),
    ('Neat Reader/Neat Reader.exe', 'Neat Reader'),
]


EPUB_APP_NAMES = (
    ('thorium', 'Thorium Reader'),
    ('calibre', 'calibre'),
    ('sumatra', 'SumatraPDF'),
    ('neat', 'Neat Reader'),
    ('kwps', 'WPS Office'),
    ('wps', 'WPS Office'),
    ('edge', 'Microsoft Edge'),
)


def epub_app_name(prog_id):
    """Friendly name for an .epub ProgId such as KWPS.EPUB.9."""
    lowered = (prog_id or '').lower()
    for token, name in EPUB_APP_NAMES:
        if token in lowered:
            return name
    return prog_id or ''


def system_epub_app():
    """Name of the program Windows itself would use to open an .epub.

    This is how the app answers "what happens when I click open" before any
    dedicated reader is installed -- Windows has an association, so startfile
    already works.
    """
    try:
        import winreg
    except ImportError:
        return ''
    prog_id = ''
    for hive, sub, value in (
        (winreg.HKEY_CURRENT_USER,
         r'Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.epub\UserChoice', 'ProgId'),
        (winreg.HKEY_CLASSES_ROOT, '.epub', ''),
    ):
        try:
            with winreg.OpenKey(hive, sub) as key:
                prog_id = str(winreg.QueryValueEx(key, value)[0] or '')
        except OSError:
            prog_id = ''
        if prog_id:
            return epub_app_name(prog_id)
    return ''


def _scan_for_reader():
    """Last resort: walk the usual install roots looking for a reader binary."""
    roots = []
    for base in (os.environ.get('LOCALAPPDATA'), os.environ.get('ProgramW6432'),
                 os.environ.get('ProgramFiles'), os.environ.get('ProgramFiles(x86)'),
                 r'D:\Program Files'):
        if not base:
            continue
        roots.append(Path(base) / 'Programs')
        roots.append(Path(base))
    for root in roots:
        if not root.is_dir():
            continue
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_dir() or not any(h in child.name.lower() for h in READER_HINTS):
                continue
            try:
                binaries = sorted(child.rglob('*.exe'))
            except OSError:
                continue
            for binary in binaries:
                name = binary.name.lower()
                if 'setup' in name or 'unins' in name or 'update' in name:
                    continue
                if ('thorium' in name or 'sumatra' in name
                        or 'ebook-viewer' in name or 'reader' in name):
                    label = ('Thorium Reader' if 'thorium' in name else
                             'calibre' if 'viewer' in name else
                             'SumatraPDF' if 'sumatra' in name else binary.stem)
                    return binary, label
    return None, ''


def find_epub_reader():
    """Locate an installed EPUB reader; caches the answer for a minute."""
    now = time.time()
    if now - READER_CACHE['checked'] < 60:
        return READER_CACHE['path'], READER_CACHE['name']
    found = (None, '')
    configured = CONFIG.get('epub_reader') or ''
    if configured and Path(configured).is_file():
        found = (Path(configured), Path(configured).stem)
    else:
        roots = [os.environ.get('LOCALAPPDATA'), os.environ.get('ProgramW6432'),
                 os.environ.get('ProgramFiles'), r'D:\Program Files']
        for root in roots:
            if found[0] or not root:
                continue
            for relative, label in READER_FOLDERS:
                candidate = Path(root) / relative
                if candidate.is_file():
                    found = (candidate, label)
                    break
        if not found[0]:
            found = _scan_for_reader()
    READER_CACHE.update({'checked': now, 'path': found[0], 'name': found[1]})
    return found


def open_epub(target):
    """Open an EPUB with the detected reader, else the system default."""
    reader, _name = find_epub_reader()
    if reader:
        subprocess.Popen([str(reader), str(target)], close_fds=True)
    elif IS_WINDOWS:
        os.startfile(str(target))  # noqa: S606 - local user action
    else:
        os.system('open ' + urllib.parse.quote(str(target)))


def search_books(query, limit=12):
    """Search the public WeRead catalogue. No sign-in required."""
    query = (query or '').strip()
    if not query:
        return []
    params = urllib.parse.urlencode({
        'keyword': query, 'maxIdx': 0, 'count': max(1, min(30, limit)),
        'fragmentSize': 120,
    })
    request = urllib.request.Request(
        SEARCH_ENDPOINT + '?' + params,
        headers={'User-Agent': BROWSER_UA, 'Referer': 'https://weread.qq.com/'})
    with urllib.request.urlopen(request, timeout=15) as response:
        payload = json.loads(response.read().decode('utf-8'))
    items = []
    for entry in payload.get('books') or []:
        info = entry.get('bookInfo') or entry
        rating = info.get('newRating')
        try:
            rating = round(int(rating) / 10, 1) if int(rating) > 0 else None
        except (TypeError, ValueError):
            rating = None
        items.append({
            'book_id': str(info.get('bookId') or ''),
            'title': info.get('title') or '',
            'author': info.get('author') or '',
            'cover': info.get('cover') or '',
            'rating': rating,
            'intro': re.sub(r'\s+', ' ', (info.get('intro') or '')).strip()[:160],
            'price': info.get('price'),
        })
    return [item for item in items if item['book_id'] and item['title']]


def find_androws_launcher():
    """Locate the Tencent Androws launcher that hosts the Android WeRead app."""
    configured = CONFIG.get('androws_launcher') or ''
    if configured and Path(configured).is_file():
        return Path(configured)
    roots = [os.environ.get('ProgramW6432'), os.environ.get('ProgramFiles'),
             r'D:\Program Files', r'E:\Program Files']
    for root in roots:
        if not root:
            continue
        candidate = Path(root) / 'Tencent' / 'Androws' / 'Application' / 'AndrowsLauncher.exe'
        if candidate.is_file():
            return candidate
    return None


def launch_weread():
    """Bring the Androws-hosted WeRead app to the front.

    Androws does not register a Windows protocol handler and its adb channel is
    offline, so there is no supported way to deep-link to one specific book.
    This launches the app; search inside it for the title we hand over.
    """
    launcher = find_androws_launcher()
    if not launcher:
        raise ValueError('未找到 Androws 启动器（AndrowsLauncher.exe），请手动打开微信读书')
    subprocess.Popen(
        [str(launcher), '--from', '2', '--launch-pkg-name', 'com.tencent.weread',
         '--launch-proc-name', 'Androws.exe'],
        close_fds=True)


def extract_python():
    """Pick a Python interpreter that can import ext4 for the VHD extraction."""
    candidates = [CONFIG.get('extract_python'), sys.executable,
                  shutil.which('python'), shutil.which('python3'),
                  shutil.which('py')]
    for candidate in candidates:
        if not candidate:
            continue
        if not (Path(candidate).is_file() or shutil.which(candidate)):
            continue
        try:
            probe = subprocess.run([candidate, '-c', 'import ext4'],
                                   capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if probe.returncode == 0:
            return candidate
    return sys.executable


def extract_script():
    return Path(__file__).resolve().parent.parent / 'scripts' / 'extract_android_cache.py'


def extract_output_dir():
    root = CONFIG.get('android_root') or ''
    if root:
        return Path(root).resolve().parent
    return Path(default_support_dir()) / 'android'


def extract_progress():
    if not EXTRACT_STATUS.is_file():
        return {'state': 'idle'}
    try:
        status = json.loads(EXTRACT_STATUS.read_text('utf-8'))
        updated = float(status.get('updated') or 0)
    except (OSError, TypeError, ValueError):
        return {'state': 'idle'}
    status['age'] = round(time.time() - updated, 1)
    if status.get('state') == 'running' and status['age'] > 900:
        status['state'] = 'stale'
    return status


def start_extract():
    """Run the read-only VHD extraction elevated, reporting progress by file."""
    script = extract_script()
    if not script.is_file():
        raise ValueError('找不到提取脚本：' + str(script))
    output = extract_output_dir()
    output.mkdir(parents=True, exist_ok=True)
    current = extract_progress()
    if current.get('state') == 'running' and current.get('age', 999) < 900:
        raise ValueError('已有提取任务在运行，请等待完成')
    EXTRACT_STATUS.unlink(missing_ok=True)
    python = extract_python()
    if IS_WINDOWS:
        parameters = '"%s" --output "%s" --status-file "%s"' % (
            script, output, EXTRACT_STATUS)
        code = ctypes.windll.shell32.ShellExecuteW(
            None, 'runas', python, parameters, None, 1)
        if code <= 32:
            raise ValueError('无法启动提取（管理员授权被取消？）')
    else:
        subprocess.Popen([python, str(script), '--output', str(output),
                          '--status-file', str(EXTRACT_STATUS)], close_fds=True)
    return {'output': str(output), 'python': python}


PAGE = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<title>微信读书导出助手 · Windows</title>
<style>
:root{--bg:#f6f7f9;--panel:#fff;--line:#e3e6ea;--text:#1f2329;--muted:#6b7280;--blue:#2563eb;--green:#16803c;--red:#c62828;--amber:#b45309}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 "Microsoft YaHei",system-ui,sans-serif}
header{background:#fff;border-bottom:1px solid var(--line);padding:16px 24px;display:flex;align-items:center;gap:12px}
h1{font-size:20px;margin:0}.subtitle{color:var(--muted);font-size:13px}
main{max-width:1120px;margin:20px auto;padding:0 20px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:16px}
.toolbar{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
input,select,button{font:inherit;border:1px solid var(--line);border-radius:6px;padding:7px 10px;background:#fff;color:var(--text)}
input[type=search]{min-width:220px}button{cursor:pointer;background:#fff}button.primary{background:var(--blue);color:#fff;border-color:var(--blue)}
button:disabled{opacity:.5;cursor:not-allowed}label{display:inline-flex;align-items:center;gap:6px;color:var(--muted)}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:middle}
th{color:var(--muted);font-weight:500;background:#fafbfc}tr:hover td{background:#f8fafc}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;background:#eef2ff;color:var(--blue)}
.badge.ready{background:#e8f5e9;color:var(--green)}.badge.failed{background:#ffebee;color:var(--red)}.badge.wait{background:#fff7ed;color:var(--amber)}
.muted{color:var(--muted);font-size:12px}.error{color:var(--red)}.notice{background:#fff7ed;border:1px solid #fed7aa;color:#9a3412;border-radius:8px;padding:10px 12px;margin-bottom:12px}
.path{font-family:Consolas,monospace;word-break:break-all;color:var(--muted)}.footer{display:flex;justify-content:space-between;gap:20px;flex-wrap:wrap}
.count{color:var(--muted);font-size:13px;margin:8px 0}
.results{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px;margin-top:12px}
.result{display:flex;gap:10px;border:1px solid var(--line);border-radius:8px;padding:10px}
.result img{width:62px;height:86px;object-fit:cover;border-radius:4px;background:#eef2f7;flex:none}
.result .t{font-weight:600;line-height:1.35}
.result .a{color:var(--muted);font-size:12px;margin-top:2px}
.result .i{color:var(--muted);font-size:12px;margin-top:4px;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.result .acts{margin-top:8px;display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.result button{padding:4px 8px;font-size:12px}
.error-notice{background:#fef2f2;border-color:#fecaca;color:#991b1b;display:flex;justify-content:space-between;align-items:center;gap:12px}
</style></head><body>
<header><h1>微信读书导出助手</h1><span class="subtitle">Windows 版 · 本地运行，不上传书籍或账号数据</span></header>
<main>
<div id="androidNotice"></div>
<div id="connNotice"></div>
<section class="card">
  <div class="toolbar">
    <input id="bookQuery" type="search" placeholder="搜索微信读书书库：书名或作者" style="min-width:300px" />
    <button id="doSearch" class="primary">搜索书库</button>
    <button id="launchWeread">打开微信读书</button>
    <span class="muted">搜到书 → 在官方客户端下载整本 → 回来点“重新提取缓存”</span>
  </div>
  <div class="count" id="searchStatus"></div>
  <div class="results" id="searchResults"></div>
</section>
<section class="card">
  <div class="toolbar">
    <input id="search" type="search" placeholder="搜索书名或作者" />
    <select id="filter"><option value="all">全部</option><option value="downloaded">已下载</option><option value="pending">待导出</option><option value="waiting">未就绪</option><option value="exported">已导出</option><option value="failed">导出失败</option></select>
    <select id="sort"><option value="pending">未导出优先</option><option value="title">书名排序</option></select>
    <label><input id="auto" type="checkbox"/> 自动导出</label>
    <label><input id="openAfter" type="checkbox"/> 导出后打开</label>
    <label>同时导出 <select id="limit"><option>1</option><option>2</option><option>3</option><option>4</option><option>5</option><option>6</option><option>7</option><option>8</option></select></label>
    <button id="refresh" class="primary">刷新书籍</button>
    <button id="batch">导出当前列表</button>
  </div>
  <div class="count" id="count"></div>
  <table><thead><tr><th style="width:34%">书名</th><th style="width:18%">作者</th><th style="width:18%">状态</th><th style="width:16%">进度</th><th>操作</th></tr></thead><tbody id="rows"></tbody></table>
</section>
<section class="card footer">
  <div><div class="muted">导出位置</div><div class="path" id="output"></div><button id="openOutput">打开文件夹</button> <button id="changeOutput">更改</button></div>
  <div><div class="muted">Mac 格式缓存根目录</div><div class="path" id="cacheRoot"></div><button id="changeCache">更改目录</button></div>
  <div><div class="muted">Android 缓存目录（可选，已提取账号目录）</div><div class="path" id="androidRoot"></div><button id="changeAndroid">更改目录</button> <button id="reExtract" class="primary">重新提取缓存</button><div class="muted" id="extractState"></div></div>
</section>
<div class="muted" id="status"></div>
</main>
<script>
let state={books:[],config:{},android:{}},failures={},active=new Set(),timer=null;
const $=id=>document.getElementById(id);
function escapeHtml(s){return String(s||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function visible(){
  const terms=$('search').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  let books=state.books.filter(b=>{
    const f=$('filter').value, failed=!!failures[b.id];
    if(f==='downloaded'&&!b.ready)return false;
    if(f==='pending'&&(b.exported||!b.ready||failed))return false;
    if(f==='waiting'&&(b.exported||b.ready||failed))return false;
    if(f==='exported'&&!b.exported)return false;
    if(f==='failed'&&(b.exported||!failed))return false;
    return terms.every(t=>((b.title||'')+' '+(b.author||'')).toLowerCase().includes(t));
  });
  const priority=b=>b.exported?3:failures[b.id]?1:b.ready?0:2;
  books.sort((a,b)=>{if($('sort').value==='pending'){const d=priority(a)-priority(b);if(d)return d}return (a.title||'').localeCompare(b.title,'zh-CN')||a.id.localeCompare(b.id)});
  return books;
}
function render(){
  const books=visible();
  $('count').textContent=`显示 ${books.length} / ${state.books.length} 本 · 已导出 ${state.books.filter(b=>b.exported).length} 本`;
  $('rows').innerHTML=books.map(b=>{
    let status=b.exported?'已导出':failures[b.id]?'导出失败':b.ready?'待导出':'未就绪';
    let cls=b.exported?'':failures[b.id]?'failed':b.ready?'ready':'wait';
    const action=b.exported?`<button data-open="${escapeHtml(b.epub)}">查看文件</button>`:`<button data-export="${escapeHtml(b.id)}" ${b.ready?'':'disabled'}>${failures[b.id]?'重试':'导出'}</button>`;
    return `<tr><td title="${escapeHtml(b.title)}">${escapeHtml(b.title)}</td><td class="muted">${escapeHtml(b.author)}</td><td><span class="badge ${cls}">${status}</span><div class="muted" title="${escapeHtml(failures[b.id]?.message||b.status)}">${escapeHtml((failures[b.id]?.message||b.status||'').slice(0,42))}</div></td><td class="muted">${b.source_cached===false?'缓存已移除':`${b.downloaded}/${b.expected} 个正文文件`}</td><td>${active.has(b.id)?'<span class="muted">正在导出…</span>':action}</td></tr>`;
  }).join('');
  $('output').textContent=state.config.output||'';
  $('cacheRoot').textContent=state.config.cache_root||'';
  $('androidRoot').textContent=state.config.android_root||'';
  $('status').textContent=(state.error?state.error+' · ':'')+'上次检查：'+state.last_checked;
  $('auto').checked=!!state.config.auto;$('limit').value=String(state.config.max_concurrent||3);
  $('openAfter').checked=!!state.config.open_after_export;
  const reader=state.reader||'';
  $('openAfter').parentElement.title=reader?('导出后用 '+reader+' 打开'):'未检测到 EPUB 阅读器，将使用系统默认程序';
  const a=state.android||{};
  if(state.config.android_root){
    $('androidNotice').innerHTML=`<div class="notice" style="background:#e8f5e9;border-color:#a7f3d0;color:#166534">正在使用 Android 明文缓存目录：${escapeHtml(state.config.android_root)}。已下载 EPUB 可直接导出。</div>`;
  }else{
    $('androidNotice').innerHTML=a.installed?`<div class="notice">检测到本机安卓版微信读书（${escapeHtml(a.vhd)}）。${escapeHtml(a.hint||'')}</div>`:'';
  }
  renderSearch();
}
async function api(path,body){
  const controller=new AbortController();
  const timer=setTimeout(()=>controller.abort(),body?300000:30000);
  let response;
  try{
    response=await fetch(path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined,signal:controller.signal});
  }catch(e){
    clearTimeout(timer);
    throw new Error('无法连接本地服务（服务已停止或正在重启），请刷新页面后重试');
  }
  clearTimeout(timer);
  try{return await response.json()}
  catch(e){throw new Error('本地服务返回了无法解析的内容（HTTP '+response.status+'）')}
}
let searchItems=[];
function renderSearch(){
  const localIds=new Set(state.books.filter(b=>b.ready).map(b=>b.book_id));
  if(!searchItems.length){$('searchResults').innerHTML='';return}
  $('searchResults').innerHTML=searchItems.map(b=>{
    const has=localIds.has(b.book_id);
    const meta=[b.author,b.rating?`推荐值 ${b.rating}%`:'',b.price?'¥'+b.price:''].filter(Boolean).map(escapeHtml).join(' · ');
    return `<div class="result">${b.cover?`<img src="${escapeHtml(b.cover)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'"/>`:''}
      <div style="min-width:0">
        <div class="t" title="${escapeHtml(b.title)}">${escapeHtml(b.title)}</div>
        <div class="a">${meta}</div>
        <div class="i">${escapeHtml(b.intro)}</div>
        <div class="acts">
          <button data-copy="${escapeHtml(b.title)}">复制书名</button>
          <button data-launch="1">打开客户端</button>
          ${has?'<span class="badge ready">已在本地</span>':'<span class="muted">尚未下载</span>'}
        </div>
      </div></div>`;
  }).join('');
}
async function doSearch(){
  const q=$('bookQuery').value.trim();
  if(!q)return;
  $('searchStatus').textContent='正在搜索…';$('searchResults').innerHTML='';
  try{
    const r=await api('/api/search?q='+encodeURIComponent(q));
    searchItems=r.items||[];
    $('searchStatus').textContent=r.ok?`找到 ${searchItems.length} 本 · 搜到的书要在官方客户端里下载整本，才能被导出`:(r.error||'搜索失败');
    renderSearch();
  }catch(e){$('searchStatus').textContent='搜索失败：'+e}
}
async function pollExtract(quiet){
  // Called once at startup, so a dead service must not become an unhandled
  // rejection that buries the real status line.
  try{
    const r=await api('/api/extract');
    const e=r.extract||{state:'idle'};
    const text={idle:'尚未运行提取',running:'正在提取，约 1 分钟…',done:'提取完成，可刷新书籍列表',stale:'上次提取未正常结束'}[e.state]||('提取失败：'+(e.message||''));
    $('extractState').textContent=text;
    return e;
  }catch(e){
    $('extractState').textContent='提取状态暂不可用';
    return {state:'unknown'};
  }
}
// Any handler that talks to the service goes through this, so a dropped
// connection always surfaces in the notice bar instead of dying silently.
function guard(fn){
  return async (...args)=>{
    try{return await fn(...args)}
    catch(e){showConn(String(e.message||e))}
  };
}
$('doSearch').onclick=guard(doSearch);
$('bookQuery').addEventListener('keydown',e=>{if(e.key==='Enter')doSearch()});
$('launchWeread').onclick=guard(async()=>{
  const r=await api('/api/launch',{});
  if(!r.ok)$('searchStatus').textContent=r.error||'无法打开微信读书';
  else $('searchStatus').textContent='已唤起微信读书，请在书架里找到这本书并下载整本';
});
$('searchResults').addEventListener('click',guard(async e=>{
  const copy=e.target.dataset?.copy, launch=e.target.dataset?.launch;
  if(copy){
    try{await navigator.clipboard.writeText(copy);$('searchStatus').textContent='已复制书名：'+copy+'（可直接粘贴到微信读书搜索框）'}
    catch(_){$('searchStatus').textContent='复制失败，请手动选中书名'}
  }
  if(launch)await $('launchWeread').onclick();
}));
$('reExtract').onclick=async()=>{
  const r=await api('/api/extract',{});
  if(!r.ok){$('extractState').textContent='提取失败：'+(r.error||'');return}
  $('extractState').textContent='已启动提取，请在弹出的窗口里允许管理员权限…';
  const started=Date.now();
  while(Date.now()-started<900000){
    await new Promise(s=>setTimeout(s,3000));
    const e=await pollExtract(true);
    if(e.state==='running'){$('extractState').textContent='正在提取，约 1 分钟…';continue}
    if(e.state==='done'){$('extractState').textContent='提取完成，已刷新书籍列表';await load();return}
    if(e.state==='error'){$('extractState').textContent='提取失败：'+(e.message||'');return}
  }
  $('extractState').textContent='提取超时，请检查弹出的控制台窗口';
};
let connError='';
function showConn(message){
  connError=message||'';
  $('connNotice').innerHTML=connError?`<div class="notice error-notice">${escapeHtml(connError)} <button id="retryConn">重试</button></div>`:'';
}
async function load(interactive){
  const button=$('refresh');
  if(interactive){button.disabled=true;button.textContent='刷新中…'}
  try{
    state=await api('/api/state');
    if(state.books){const ids=new Set(state.books.map(b=>b.id));Object.keys(failures).forEach(k=>{if(!ids.has(k))delete failures[k]})}
    showConn('');
    render();
    return true;
  }catch(e){
    showConn(String(e.message||e));
    $('status').innerHTML='<span class="error">'+escapeHtml(String(e.message||e))+'</span>';
    return false;
  }finally{
    if(interactive){button.disabled=false;button.textContent='刷新书籍'}
  }
}
async function doExport(id){
  if(active.has(id))return;active.add(id);render();
  try{const r=await api('/api/export',{id});if(r.ok){delete failures[id]}else{failures[id]={message:r.result?.error||r.error||'导出失败'}}}
  catch(e){failures[id]={message:String(e)}}
  active.delete(id);await load();
}
async function batch(){
  const books=visible().filter(b=>b.ready&&!b.exported&&!active.has(b.id));
  const limit=Number($('limit').value)||3;
  let index=0;
  async function workerLoop(){while(index<books.length){const book=books[index++];await doExport(book.id)}}
  await Promise.all(Array.from({length:Math.min(limit,books.length)},workerLoop));
}
$('rows').addEventListener('click',async e=>{
  const exportId=e.target.dataset?.export,openPath=e.target.dataset?.open;
  if(exportId)await doExport(exportId);
  if(openPath)await api('/api/open',{path:openPath});
});
$('refresh').onclick=()=>load(true);
$('batch').onclick=batch;
$('search').oninput=render;$('filter').onchange=render;$('sort').onchange=render;
$('auto').onchange=async()=>{await api('/api/config',{auto:$('auto').checked});schedule()};
$('openAfter').onchange=async()=>{await api('/api/config',{open_after_export:$('openAfter').checked})};
$('limit').onchange=()=>api('/api/config',{max_concurrent:Number($('limit').value)});
$('openOutput').onclick=()=>api('/api/open',{path:state.config.output});
$('changeOutput').onclick=async()=>{
  const path=prompt('输入导出目录',state.config.output);
  if(path){await api('/api/config',{output:path});await load()}
};
$('changeCache').onclick=async()=>{
  const path=prompt('输入 Mac 格式微信读书缓存根目录（包含 Library 和 Documents）',state.config.cache_root);
  if(path){await api('/api/config',{cache_root:path});await load()}
};
$('changeAndroid').onclick=async()=>{
  const path=prompt('输入 Android 账号缓存目录（包含 WRReader 和 books），留空则使用 Mac 格式缓存',state.config.android_root||'');
  if(path!==null){await api('/api/config',{android_root:path});await load()}
};
function schedule(){
  if(timer){clearInterval(timer);timer=null}
  if(state.config.auto)timer=setInterval(async()=>{
    try{
      if(!await load())return;
      if(!state.config.auto)return;
      const limit=Number(state.config.max_concurrent)||3;
      const slots=Math.max(0,limit-active.size);
      if(!slots)return;
      const ready=state.books.filter(b=>b.ready&&!b.exported&&!failures[b.id]&&!active.has(b.id)).slice(0,slots);
      await Promise.all(ready.map(b=>doExport(b.id)));
    }catch(e){
      showConn('自动刷新失败：'+String(e.message||e));
    }
  },15000);
}
document.addEventListener('click',e=>{if(e.target.id==='retryConn')load(true)});
window.addEventListener('unhandledrejection',e=>{
  const reason=e.reason||{};
  $('status').innerHTML='<span class="error">操作失败：'+escapeHtml(String(reason.message||reason))+'</span>';
});
window.addEventListener('error',e=>{
  if(e.message)$('status').innerHTML='<span class="error">页面脚本错误：'+escapeHtml(e.message)+'</span>';
});
load(true).then(schedule);
pollExtract(true);
</script></body></html>'''


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, payload, content_type='application/json; charset=utf-8'):
        body = payload if isinstance(payload, bytes) else payload.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get('Content-Length', '0') or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode('utf-8'))
        except ValueError:
            return {}

    def do_GET(self):
        if self.path in ('/', '/index.html'):
            self._send(PAGE, 'text/html; charset=utf-8')
        elif self.path.startswith('/api/state'):
            self._send(json.dumps(snapshot(), ensure_ascii=False))
        elif self.path.startswith('/api/search'):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            try:
                items = search_books((query.get('q') or [''])[0],
                                     int((query.get('limit') or ['12'])[0]))
                response = {'ok': True, 'items': items}
            except Exception as exc:
                response = {'ok': False, 'error': '搜索失败：' + str(exc), 'items': []}
            self._send(json.dumps(response, ensure_ascii=False))
        elif self.path.startswith('/api/extract'):
            self._send(json.dumps({'ok': True, 'extract': extract_progress()},
                                  ensure_ascii=False))
        else:
            self.send_error(404)

    def do_POST(self):
        data = self._body()
        try:
            if self.path == '/api/export':
                result = run_export(data.get('id', ''))
                response = {'ok': True, **result}
            elif self.path == '/api/config':
                allowed = ('output', 'cache_root', 'android_root', 'auto',
                           'max_concurrent', 'androws_launcher', 'extract_python',
                           'epub_reader', 'open_after_export')
                for key in allowed:
                    if key in data:
                        CONFIG[key] = data[key]
                CONFIG['max_concurrent'] = max(1, min(8, int(CONFIG['max_concurrent'])))
                worker.DATA = Path(CONFIG['cache_root'])
                save_config(CONFIG)
                response = {'ok': True, 'config': CONFIG}
            elif self.path == '/api/open':
                open_path(data.get('path', ''))
                response = {'ok': True}
            elif self.path == '/api/launch':
                launch_weread()
                response = {'ok': True}
            elif self.path == '/api/extract':
                response = {'ok': True, 'extract': extract_progress(),
                            'started': start_extract()}
            else:
                self.send_error(404)
                return
        except Exception as exc:
            response = {'ok': False, 'error': str(exc), 'result': {'error': str(exc)}}
        self._send(json.dumps(response, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    url = 'http://' + args.host + ':' + str(args.port) + '/'
    print('Windows 微信读书导出助手已启动：' + url)
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
