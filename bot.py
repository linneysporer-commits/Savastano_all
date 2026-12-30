#!/usr/bin/env python3
"""Ghellab All-in-One Telegram Bot — single-file edition.

News + Quran + Adhkar + AI + Files + Downloads.
Run: TELEGRAM_BOT_TOKEN=... python3 bot.py
"""

from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import mimetypes
import os
import random
import re
import socket
import subprocess
import textwrap
import threading
import time
import traceback
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

class Telegram:

    def __init__(self, token: str):
        self.token = token
        self.base = f'https://api.telegram.org/bot{token}'

    def api(self, method: str, payload: dict | None=None, timeout: int=40) -> dict:
        data = json.dumps(payload or {}).encode() if payload is not None else None
        req = urllib.request.Request(f'{self.base}/{method}', data=data, headers={'Content-Type': 'application/json', 'User-Agent': 'GhellabAllInOneBot/1.0'})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            result = json.loads(response.read().decode())
        if not result.get('ok'):
            raise RuntimeError(str(result))
        return result.get('result')

    def send_message(self, chat_id: int | str, text: str, keyboard: dict | None=None) -> None:
        for i in range(0, len(text), 3900):
            payload = {'chat_id': chat_id, 'text': text[i:i + 3900], 'parse_mode': 'HTML', 'disable_web_page_preview': True}
            if keyboard and i == 0:
                payload['reply_markup'] = keyboard
            self.api('sendMessage', payload)

    def answer_callback(self, callback_id: str, text: str='') -> None:
        try:
            self.api('answerCallbackQuery', {'callback_query_id': callback_id, 'text': text})
        except Exception:
            pass

    def send_audio_url(self, chat_id: int | str, url: str, title: str) -> None:
        self.api('sendAudio', {'chat_id': chat_id, 'audio': url, 'title': title})

    def send_file(self, chat_id: int | str, path: Path, caption: str='') -> None:
        method = 'sendDocument'
        field = 'document'
        suffix = path.suffix.lower()
        if suffix in {'.mp4', '.mov', '.mkv', '.webm'}:
            method, field = ('sendVideo', 'video')
        elif suffix in {'.mp3', '.m4a', '.ogg', '.wav'}:
            method, field = ('sendAudio', 'audio')
        elif suffix in {'.jpg', '.jpeg', '.png', '.webp'}:
            method, field = ('sendPhoto', 'photo')
        boundary = '----ghellab' + uuid.uuid4().hex
        mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        body = bytearray()

        def add_field(name: str, value: str) -> None:
            body.extend(f'--{boundary}\r\n'.encode())
            body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
            body.extend(value.encode() + b'\r\n')
        add_field('chat_id', str(chat_id))
        if caption:
            add_field('caption', caption[:1000])
        body.extend(f'--{boundary}\r\n'.encode())
        body.extend(f'Content-Disposition: form-data; name="{field}"; filename="{path.name}"\r\n'.encode())
        body.extend(f'Content-Type: {mime}\r\n\r\n'.encode())
        body.extend(path.read_bytes())
        body.extend(f'\r\n--{boundary}--\r\n'.encode())
        req = urllib.request.Request(f'{self.base}/{method}', data=bytes(body), headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})
        with urllib.request.urlopen(req, timeout=180) as response:
            result = json.loads(response.read().decode())
        if not result.get('ok'):
            raise RuntimeError(str(result))

    def download_file(self, file_id: str, destination: Path) -> Path:
        info = self.api('getFile', {'file_id': file_id})
        file_path = info['file_path']
        url = f'https://api.telegram.org/file/bot{self.token}/{file_path}'
        destination.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={'User-Agent': 'GhellabAllInOneBot/1.0'})
        with urllib.request.urlopen(req, timeout=120) as response, destination.open('wb') as out:
            while (chunk := response.read(1024 * 256)):
                out.write(chunk)
        return destination

def inline_keyboard(rows: list[list[tuple[str, str]]]) -> dict:
    return {'inline_keyboard': [[{'text': text, 'callback_data': data} for text, data in row] for row in rows]}

NEWS_ROOT = Path(__file__).resolve().parent
NEWS_CONFIG = NEWS_ROOT / 'config.json'
NEWS_SEEN = NEWS_ROOT / 'seen_news.json'

@dataclass
class NewsItem:
    source: str
    title: str
    link: str
    summary: str = ''

    @property
    def key(self) -> str:
        return hashlib.sha256(f'{self.source}|{self.link}|{self.title}'.encode()).hexdigest()

def news_load_config() -> dict:
    return json.loads(NEWS_CONFIG.read_text(encoding='utf-8'))

def news_clean(value: str | None) -> str:
    if not value:
        return ''
    return re.sub('\\s+', ' ', html.unescape(re.sub('<[^>]+>', ' ', value))).strip()

def news_child(entry: ET.Element, names: tuple[str, ...]) -> str:
    for node in list(entry):
        local = node.tag.rsplit('}', 1)[-1].lower()
        if local in names:
            return (node.attrib.get('href') or news_clean(node.text)).strip()
    return ''

def news_parse_feed(data: bytes, source: str) -> list[NewsItem]:
    root = ET.fromstring(data)
    items = []
    for entry in root.iter():
        if entry.tag.rsplit('}', 1)[-1].lower() not in {'item', 'entry'}:
            continue
        title = news_child(entry, ('title',))
        link = news_child(entry, ('link', 'guid', 'id'))
        summary = news_child(entry, ('description', 'summary', 'content'))
        if title and link:
            items.append(NewsItem(source, title, link, summary[:500]))
    return items

def news_fetch(feed: dict) -> list[NewsItem]:
    req = urllib.request.Request(feed['url'], headers={'User-Agent': 'GhellabAllInOneBot/1.0'})
    with urllib.request.urlopen(req, timeout=30) as response:
        return news_parse_feed(response.read(), feed['name'])

def news_matches(item: NewsItem, feed: dict) -> bool:
    text = f'{item.title} {item.summary}'.casefold()
    keywords = [str(x).casefold() for x in feed.get('keywords', []) if str(x).strip()]
    excludes = [str(x).casefold() for x in feed.get('exclude', []) if str(x).strip()]
    if any((x in text for x in excludes)):
        return False
    return not keywords or any((x in text for x in keywords))

def news_latest(limit_per_feed: int=3) -> list[tuple[str, list[NewsItem]]]:
    result = []
    for feed in news_load_config().get('feeds', []):
        if not feed.get('enabled', True):
            continue
        try:
            items = [i for i in news_fetch(feed) if news_matches(i, feed)][:limit_per_feed]
        except Exception:
            continue
        if items:
            result.append((feed['name'], items))
    return result

def news_format_group(name: str, items: list[NewsItem]) -> str:
    lines = [f'📰 <b>{html.escape(name)}</b>']
    for item in items:
        lines.append(f'• <a href="{html.escape(item.link, quote=True)}">{html.escape(item.title)}</a>')
    return '\n'.join(lines)

def news_load_seen() -> set[str]:
    if not NEWS_SEEN.exists():
        return set()
    try:
        return set(json.loads(NEWS_SEEN.read_text(encoding='utf-8')).get('seen', []))
    except Exception:
        return set()

def news_save_seen(seen: set[str]) -> None:
    NEWS_SEEN.parent.mkdir(parents=True, exist_ok=True)
    NEWS_SEEN.write_text(json.dumps({'seen': sorted(seen)[-5000:]}, indent=2), encoding='utf-8')

def news_collect_new() -> list[tuple[str, list[NewsItem]]]:
    seen = news_load_seen()
    first = not NEWS_SEEN.exists()
    updated = set(seen)
    groups = []
    for feed in news_load_config().get('feeds', []):
        if not feed.get('enabled', True):
            continue
        try:
            items = news_fetch(feed)
        except Exception:
            continue
        fresh = []
        for item in items:
            if item.key in updated:
                continue
            updated.add(item.key)
            if news_matches(item, feed):
                fresh.append(item)
        if fresh and (not first):
            groups.append((feed['name'], fresh[:int(feed.get('max_items', 5))]))
    news_save_seen(updated)
    return groups

QURAN_BASE = 'https://api.alquran.cloud/v1'

def quran_get(path: str) -> dict:
    req = urllib.request.Request(QURAN_BASE + path, headers={'User-Agent': 'GhellabAllInOneBot/1.0', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as response:
        data = json.loads(response.read().decode())
    if data.get('code') != 200:
        raise RuntimeError('Quran API error')
    return data['data']

def quran_surah(number: int, limit: int=20) -> str:
    if not 1 <= number <= 114:
        raise ValueError('رقم السورة يجب أن يكون بين 1 و114')
    data = quran_get(f'/surah/{number}/quran-uthmani')
    ayahs = data.get('ayahs', [])[:limit]
    lines = [f'📖 <b>{html.escape(data.get('name', ''))}</b> — {html.escape(data.get('englishName', ''))}']
    for quran_ayah in ayahs:
        lines.append(f'{html.escape(quran_ayah['text'])} ﴿{quran_ayah['numberInSurah']}﴾')
    if len(data.get('ayahs', [])) > limit:
        lines.append(f'\nعرضت أول {limit} آية من {len(data['ayahs'])}. استعمل /ayah {number}:رقم_الآية لآية محددة، أو /audio {number} للاستماع.')
    return '\n'.join(lines)

def quran_ayah(reference: str) -> str:
    ref = urllib.parse.quote(reference.strip(), safe=':')
    data = quran_get(f'/ayah/{ref}/quran-uthmani')
    surah_name = data.get('surah', {}).get('name', '')
    return f'📖 <b>{html.escape(surah_name)}</b> — الآية {data.get('numberInSurah')}\n\n{html.escape(data.get('text', ''))}'

def quran_tafsir(reference: str) -> str:
    ref = urllib.parse.quote(reference.strip(), safe=':')
    data = quran_get(f'/ayah/{ref}/ar.muyassar')
    surah_name = data.get('surah', {}).get('name', '')
    return f'📚 <b>تفسير {html.escape(surah_name)}</b> — الآية {data.get('numberInSurah')}\n\n{html.escape(data.get('text', ''))}'

def quran_audio_url(number: int, edition: str='ar.alafasy') -> tuple[str, str]:
    if not 1 <= number <= 114:
        raise ValueError('رقم السورة يجب أن يكون بين 1 و114')
    data = quran_get(f'/surah/{number}')
    name = data.get('name', f'سورة {number}')
    return (f'https://cdn.islamic.network/quran/audio-surah/128/{edition}/{number}.mp3', name)

def quran_search(keyword: str, limit: int=10) -> str:
    if not keyword.strip():
        raise ValueError('اكتب كلمة للبحث')
    q = urllib.parse.quote(keyword.strip())
    data = quran_get(f'/search/{q}/all/quran-uthmani')
    matches = data.get('matches', [])[:limit]
    if not matches:
        return 'لم أجد نتائج لهذه الكلمة.'
    lines = [f'🔎 نتائج البحث عن: <b>{html.escape(keyword)}</b>']
    for match in matches:
        surah_name = match.get('surah', {}).get('name', '')
        lines.append(f'\n<b>{html.escape(surah_name)} {match.get('numberInSurah')}</b>\n{html.escape(match.get('text', ''))}')
    return '\n'.join(lines)

ADHKAR_DATA = {'evening': [{'repeat': 1, 'text': 'أمسينا وأمسى الملك لله، والحمد لله، لا إله إلا الله وحده لا شريك له، له الملك وله الحمد وهو على كل شيء قدير.'}, {'repeat': 1, 'text': 'اللهم بك أمسينا، وبك أصبحنا، وبك نحيا، وبك نموت، وإليك المصير.'}, {'repeat': 3, 'text': 'رضيت بالله رباً، وبالإسلام ديناً، وبمحمد صلى الله عليه وسلم نبياً.'}, {'repeat': 3, 'text': 'بسم الله الذي لا يضر مع اسمه شيء في الأرض ولا في السماء وهو السميع العليم.'}, {'repeat': 3, 'text': 'أعوذ بكلمات الله التامات من شر ما خلق.'}, {'repeat': 100, 'text': 'سبحان الله وبحمده.'}, {'repeat': 10, 'text': 'لا إله إلا الله وحده لا شريك له، له الملك وله الحمد وهو على كل شيء قدير.'}, {'repeat': 100, 'text': 'أستغفر الله وأتوب إليه.'}], 'general': [{'repeat': 1, 'text': 'سبحان الله وبحمده، سبحان الله العظيم.'}, {'repeat': 1, 'text': 'لا حول ولا قوة إلا بالله.'}, {'repeat': 10, 'text': 'اللهم صل وسلم وبارك على نبينا محمد.'}, {'repeat': 1, 'text': 'يا حي يا قيوم برحمتك أستغيث، أصلح لي شأني كله، ولا تكلني إلى نفسي طرفة عين.'}, {'repeat': 1, 'text': 'اللهم إني أسألك العفو والعافية في الدنيا والآخرة.'}], 'morning': [{'repeat': 1, 'text': 'أصبحنا وأصبح الملك لله، والحمد لله، لا إله إلا الله وحده لا شريك له، له الملك وله الحمد وهو على كل شيء قدير.'}, {'repeat': 1, 'text': 'اللهم بك أصبحنا، وبك أمسينا، وبك نحيا، وبك نموت، وإليك النشور.'}, {'repeat': 1, 'text': 'اللهم إني أسألك علماً نافعاً، ورزقاً طيباً، وعملاً متقبلاً.'}, {'repeat': 3, 'text': 'رضيت بالله رباً، وبالإسلام ديناً، وبمحمد صلى الله عليه وسلم نبياً.'}, {'repeat': 3, 'text': 'بسم الله الذي لا يضر مع اسمه شيء في الأرض ولا في السماء وهو السميع العليم.'}, {'repeat': 100, 'text': 'سبحان الله وبحمده.'}, {'repeat': 10, 'text': 'لا إله إلا الله وحده لا شريك له، له الملك وله الحمد وهو على كل شيء قدير.'}, {'repeat': 100, 'text': 'أستغفر الله وأتوب إليه.'}], 'sleep': [{'repeat': 1, 'text': 'باسمك اللهم أموت وأحيا.'}, {'repeat': 3, 'text': 'اللهم قني عذابك يوم تبعث عبادك.'}, {'repeat': 33, 'text': 'سبحان الله.'}, {'repeat': 33, 'text': 'الحمد لله.'}, {'repeat': 34, 'text': 'الله أكبر.'}, {'repeat': 1, 'text': 'آية الكرسي: الله لا إله إلا هو الحي القيوم، لا تأخذه سنة ولا نوم، له ما في السماوات وما في الأرض.'}]}

ADHKAR_TITLES = {'morning': '🌅 أذكار الصباح', 'evening': '🌙 أذكار المساء', 'sleep': '🛏️ أذكار النوم', 'general': '🤲 أذكار عامة'}
ADHKAR_ALIASES = {'صباح': 'morning', 'morning': 'morning', 'مساء': 'evening', 'evening': 'evening', 'نوم': 'sleep', 'sleep': 'sleep', 'عام': 'general', 'general': 'general'}

def adhkar_load() -> dict:
    return ADHKAR_DATA

def adhkar_category(name: str) -> str:
    key = ADHKAR_ALIASES.get(name.strip().lower(), 'general')
    items = adhkar_load().get(key, [])
    lines = [f'<b>{ADHKAR_TITLES[key]}</b>']
    for i, item in enumerate(items, 1):
        repeat = item.get('repeat', 1)
        suffix = f' <i>({repeat} مرات)</i>' if repeat > 1 else ''
        lines.append(f'\n{i}. {html.escape(item['text'])}{suffix}')
    return '\n'.join(lines)

def adhkar_random() -> str:
    all_items = [item for items in adhkar_load().values() for item in items]
    item = random.choice(all_items)
    return f'🤲 {html.escape(item['text'])}'

def ai_ask(prompt: str, system: str='أنت مساعد مفيد. أجب بالعربية بوضوح واختصار ما لم يطلب المستخدم غير ذلك.') -> str:
    api_key = os.getenv('AI_API_KEY', '').strip()
    if not api_key:
        return 'الذكاء الاصطناعي غير مفعّل بعد. أضف AI_API_KEY في ملف .env أو Secrets، ويمكنك أيضاً ضبط AI_BASE_URL وAI_MODEL لأي خدمة متوافقة مع OpenAI.'
    base = os.getenv('AI_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
    model = os.getenv('AI_MODEL', 'gpt-4o-mini')
    payload = {'model': model, 'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': prompt[:12000]}], 'temperature': 0.4}
    req = urllib.request.Request(f'{base}/chat/completions', data=json.dumps(payload).encode(), headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json', 'User-Agent': 'GhellabAllInOneBot/1.0'})
    with urllib.request.urlopen(req, timeout=90) as response:
        data = json.loads(response.read().decode())
    return data['choices'][0]['message']['content'].strip()

FILES_ROOT = Path(__file__).resolve().parent
FILES_DATA = FILES_ROOT / 'runtime_data'
MAX_DOWNLOAD_MB = int(os.getenv('MAX_DOWNLOAD_MB', '45'))

def files_safe_name(name: str) -> str:
    name = Path(name or 'file').name
    return re.sub('[^\\w.\\- ]+', '_', name, flags=re.UNICODE)[:120] or 'file'

def files_human_size(size: int) -> str:
    units = ['B', 'KB', 'MB', 'GB']
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f'{value:.1f} {unit}'
        value /= 1024
    return f'{size} B'

def files_make_zip(files: list[Path], output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for file in files:
            if file.exists():
                archive.write(file, arcname=file.name)
    return output

def files_extract_zip(path: Path, output_dir: Path, max_files: int=20) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    extracted = []
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if info.is_dir() or len(extracted) >= max_files:
                continue
            target = (output_dir / files_safe_name(info.filename)).resolve()
            if output_dir.resolve() not in target.parents:
                continue
            target.write_bytes(archive.read(info))
            extracted.append(target)
    return extracted

def files_text_to_pdf(text: str, output: Path, title: str='Document') -> Path:
    """Create a simple PDF. Arabic shaping is limited; best for Latin text."""
    lines: list[str] = []
    for paragraph in text.splitlines() or ['']:
        lines.extend(textwrap.wrap(paragraph, width=95) or [''])
    pages = [lines[i:i + 48] for i in range(0, len(lines), 48)] or [[]]
    objects: list[bytes] = []

    def add(obj: bytes) -> int:
        objects.append(obj)
        return len(objects)
    font_id = add(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
    page_ids = []
    content_ids = []
    for page in pages:
        stream_lines = ['BT', '/F1 11 Tf', '50 790 Td', '14 TL']
        for line in page:
            safe = line.encode('latin-1', 'replace').decode('latin-1')
            safe = safe.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
            stream_lines.append(f'({safe}) Tj')
            stream_lines.append('T*')
        stream_lines.append('ET')
        stream = '\n'.join(stream_lines).encode('latin-1', 'replace')
        content_id = add(b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream')
        content_ids.append(content_id)
        page_ids.append(None)
    pages_id_placeholder = len(objects) + len(page_ids) + 1
    for i, content_id in enumerate(content_ids):
        page = f'<< /Type /Page /Parent {pages_id_placeholder} 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>'.encode()
        page_ids[i] = add(page)
    kids = ' '.join((f'{pid} 0 R' for pid in page_ids))
    pages_id = add(f'<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>'.encode())
    catalog_id = add(f'<< /Type /Catalog /Pages {pages_id} 0 R >>'.encode())
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('wb') as f:
        f.write(b'%PDF-1.4\n')
        offsets = []
        for i, obj in enumerate(objects, 1):
            offsets.append(f.tell())
            f.write(f'{i} 0 obj\n'.encode() + obj + b'\nendobj\n')
        xref = f.tell()
        f.write(f'xref\n0 {len(objects) + 1}\n'.encode())
        f.write(b'0000000000 65535 f \n')
        for offset in offsets:
            f.write(f'{offset:010d} 00000 n \n'.encode())
        f.write(f'trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref}\n%%EOF'.encode())
    return output

def files_validate_public_url(url: str) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname:
        raise ValueError('الرابط غير صالح')
    host = parsed.hostname.lower()
    if host in {'localhost'} or host.endswith('.local'):
        raise ValueError('هذا الرابط غير مسموح')
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ValueError('تعذر الوصول إلى الموقع') from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError('هذا الرابط غير مسموح')
    return parsed

def files_download_direct(url: str, output_dir: Path) -> Path:
    parsed = files_validate_public_url(url)
    name = files_safe_name(urllib.parse.unquote(Path(parsed.path).name) or 'download.bin')
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / name
    req = urllib.request.Request(url, headers={'User-Agent': 'GhellabAllInOneBot/1.0'})
    limit = MAX_DOWNLOAD_MB * 1024 * 1024
    total = 0
    with urllib.request.urlopen(req, timeout=120) as response, output.open('wb') as f:
        while (chunk := response.read(1024 * 256)):
            total += len(chunk)
            if total > limit:
                f.close()
                output.unlink(missing_ok=True)
                raise ValueError(f'الملف أكبر من الحد المسموح ({MAX_DOWNLOAD_MB} MB)')
            f.write(chunk)
    return output

def files_download_media(url: str, output_dir: Path, audio_only: bool=False) -> Path:
    files_validate_public_url(url)
    output_dir.mkdir(parents=True, exist_ok=True)
    before = set(output_dir.iterdir())
    command = ['yt-dlp', '--no-playlist', '--max-filesize', f'{MAX_DOWNLOAD_MB}M', '-o', str(output_dir / '%(title).80s.%(ext)s')]
    if audio_only:
        command += ['-x', '--audio-format', 'mp3']
    else:
        command += ['-f', 'bv*[height<=720]+ba/b[height<=720]/b', '--merge-output-format', 'mp4']
    command.append(url)
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=300)
    except FileNotFoundError as exc:
        raise RuntimeError('yt-dlp غير مثبت على الخادم') from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError('تعذر تحميل هذا الرابط. تأكد أنه عام وأنك تملك حق تحميله.') from exc
    new_files = [p for p in output_dir.iterdir() if p not in before and p.is_file()]
    if not new_files:
        raise RuntimeError('لم يتم إنشاء ملف من هذا الرابط')
    return max(new_files, key=lambda p: p.stat().st_mtime)

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "runtime_data"
STATE_FILE = DATA / "state.json"
LOCK = threading.Lock()

MAIN_KEYBOARD = inline_keyboard(
    [
        [("📰 الأخبار", "news"), ("📖 القرآن", "quran")],
        [("🤲 الأذكار", "adhkar"), ("🤖 الذكاء الاصطناعي", "ai")],
        [("📁 الملفات", "files"), ("⬇️ التحميل", "download")],
        [("🔔 اشترك في الأخبار", "subscribe"), ("🔕 إلغاء الاشتراك", "unsubscribe")],
    ]
)

HELP = """<b>🤖 بوت غلاب الشامل</b>

<b>📰 الأخبار</b>
/news — آخر الأخبار
/subscribe — تنبيهات الأخبار الجديدة
/unsubscribe — إيقاف التنبيهات

<b>📖 القرآن</b>
/surah 36 — قراءة سورة
/ayah 2:255 — آية محددة
/tafsir 2:255 — تفسير آية
/audio 36 — تلاوة سورة
/qsearch الرحمة — البحث في القرآن

<b>🤲 الأذكار</b>
/adhkar morning — أذكار الصباح
/adhkar evening — أذكار المساء
/adhkar sleep — أذكار النوم
/dhikr — ذكر عشوائي

<b>🤖 الذكاء الاصطناعي</b>
/ai سؤالك — اسأل الذكاء الاصطناعي
/summary النص — تلخيص
/translate النص — ترجمة

<b>📁 الملفات</b>
أرسل ملفاً للبوت، ثم اختر: معلومات، ضغط ZIP، فك ZIP، أو تحويل نص إلى PDF.
/zip — ابدأ جمع ملفات ثم /done

<b>⬇️ التحميل</b>
/download رابط — تحميل فيديو أو ملف عام
/mp3 رابط — تحميل الصوت فقط
استعمل التحميل فقط للمحتوى الذي تملك حق تحميله.
"""


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"subscribers": [], "adhkar_subscribers": [], "last_adhkar": {}}


def save_state(state: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


class Bot:
    def __init__(self, token: str):
        self.tg = Telegram(token)
        self.state = load_state()
        self.zip_sessions: dict[int, list[Path]] = {}
        self.last_files: dict[int, Path] = {}
        self.owner_id = os.getenv("OWNER_CHAT_ID", "").strip()

    def allowed(self, chat_id: int) -> bool:
        return not self.owner_id or str(chat_id) == self.owner_id

    def reply(self, chat_id: int, text: str, keyboard: dict | None = None) -> None:
        self.tg.send_message(chat_id, text, keyboard)

    def handle_text(self, chat_id: int, text: str) -> None:
        text = text.strip()
        if not text:
            return
        parts = text.split(maxsplit=1)
        command = parts[0].split("@")[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        try:
            if command in {"/start", "/help", "/menu"}:
                self.reply(chat_id, HELP, MAIN_KEYBOARD)
            elif command == "/id":
                self.reply(chat_id, f"Chat ID: <code>{chat_id}</code>")
            elif command == "/news":
                self.send_latest_news(chat_id)
            elif command == "/subscribe":
                self.subscribe(chat_id, "subscribers")
                self.reply(chat_id, "✅ تم الاشتراك في تنبيهات الأخبار الجديدة.")
            elif command == "/unsubscribe":
                self.unsubscribe(chat_id, "subscribers")
                self.reply(chat_id, "🔕 تم إلغاء اشتراك تنبيهات الأخبار.")
            elif command == "/adhkar_reminders":
                self.subscribe(chat_id, "adhkar_subscribers")
                self.reply(chat_id, "✅ سأرسل أذكار الصباح والمساء في الأوقات المضبوطة في الإعدادات.")
            elif command == "/surah":
                self.reply(chat_id, quran_surah(int(arg or "1")))
            elif command == "/ayah":
                self.reply(chat_id, quran_ayah(arg or "2:255"))
            elif command == "/tafsir":
                self.reply(chat_id, quran_tafsir(arg or "2:255"))
            elif command == "/audio":
                url, name = quran_audio_url(int(arg or "36"))
                self.tg.send_audio_url(chat_id, url, name)
            elif command == "/qsearch":
                self.reply(chat_id, quran_search(arg))
            elif command == "/adhkar":
                self.reply(chat_id, adhkar_category(arg or "morning"))
            elif command == "/dhikr":
                self.reply(chat_id, adhkar_random())
            elif command == "/ai":
                self.reply(chat_id, "🤖 " + html.escape(ai_ask(arg)) if arg else "اكتب سؤالك بعد /ai")
            elif command == "/summary":
                result = ai_ask("لخص النص التالي في نقاط واضحة:\n\n" + arg)
                self.reply(chat_id, "📝 " + html.escape(result))
            elif command == "/translate":
                result = ai_ask(
                    "ترجم النص التالي: إذا كان عربياً ترجمه إلى الفرنسية، وإذا كان بغير العربية ترجمه إلى العربية. أعد الترجمة فقط:\n\n" + arg
                )
                self.reply(chat_id, "🌍 " + html.escape(result))
            elif command == "/zip":
                self.zip_sessions[chat_id] = []
                self.reply(chat_id, "📦 أرسل الملفات واحداً واحداً، وعندما تنتهي أرسل /done")
            elif command == "/done":
                self.finish_zip(chat_id)
            elif command == "/download":
                self.download(chat_id, arg, audio_only=False)
            elif command == "/mp3":
                self.download(chat_id, arg, audio_only=True)
            elif re.match(r"https?://", text):
                self.reply(
                    chat_id,
                    "اختر نوع التحميل:",
                    inline_keyboard(
                        [[("🎬 فيديو/ملف", f"dl:video:{text}"), ("🎵 صوت MP3", f"dl:audio:{text}")]]
                    ),
                )
            else:
                # Free text goes to AI when configured; otherwise show the menu.
                if os.getenv("AI_API_KEY"):
                    self.reply(chat_id, "🤖 " + html.escape(ai_ask(text)))
                else:
                    self.reply(chat_id, HELP, MAIN_KEYBOARD)
        except Exception as exc:
            traceback.print_exc()
            self.reply(chat_id, f"⚠️ حدث خطأ: {html.escape(str(exc))}")

    def subscribe(self, chat_id: int, key: str) -> None:
        with LOCK:
            values = self.state.setdefault(key, [])
            if chat_id not in values:
                values.append(chat_id)
            save_state(self.state)

    def unsubscribe(self, chat_id: int, key: str) -> None:
        with LOCK:
            self.state[key] = [x for x in self.state.get(key, []) if x != chat_id]
            save_state(self.state)

    def send_latest_news(self, chat_id: int) -> None:
        groups = news_latest(3)
        if not groups:
            self.reply(chat_id, "لا توجد أخبار متاحة الآن.")
            return
        for name, items in groups:
            self.reply(chat_id, news_format_group(name, items))

    def finish_zip(self, chat_id: int) -> None:
        paths = self.zip_sessions.pop(chat_id, [])
        if not paths:
            self.reply(chat_id, "لا توجد ملفات. أرسل /zip ثم أرسل الملفات.")
            return
        output = DATA / "out" / str(chat_id) / f"files-{int(time.time())}.zip"
        files_make_zip(paths, output)
        self.tg.send_file(chat_id, output, "📦 ملفاتك مضغوطة")

    def download(self, chat_id: int, url: str, audio_only: bool) -> None:
        if not url:
            self.reply(chat_id, "أرسل الرابط بعد الأمر، مثال:\n/download https://example.com/video")
            return
        self.reply(chat_id, "⏳ جاري التحميل…")
        output_dir = DATA / "downloads" / str(chat_id) / str(int(time.time()))
        try:
            path = files_download_media(url, output_dir, audio_only=audio_only)
        except Exception:
            # Direct files (PDF, MP3, ZIP...) do not need yt-dlp.
            path = files_download_direct(url, output_dir)
        if path.stat().st_size > 49 * 1024 * 1024:
            self.reply(chat_id, "الملف كبير جداً للإرسال عبر بوت تلغرام (الحد تقريباً 50 MB).")
            return
        self.tg.send_file(chat_id, path, "✅ تم التحميل")

    def handle_document(self, chat_id: int, message: dict) -> None:
        document = message.get("document") or {}
        photo = message.get("photo") or []
        if document:
            file_id = document["file_id"]
            name = files_safe_name(document.get("file_name", "file.bin"))
            size = int(document.get("file_size", 0))
        elif photo:
            best = photo[-1]
            file_id = best["file_id"]
            name = f"photo-{int(time.time())}.jpg"
            size = int(best.get("file_size", 0))
        else:
            return
        if size > 20 * 1024 * 1024:
            self.reply(chat_id, "حجم الملف أكبر من 20 MB، وهو حد تحميل الملفات عبر Bot API.")
            return
        destination = DATA / "inbox" / str(chat_id) / f"{int(time.time())}-{name}"
        self.tg.download_file(file_id, destination)
        self.last_files[chat_id] = destination

        if chat_id in self.zip_sessions:
            self.zip_sessions[chat_id].append(destination)
            self.reply(
                chat_id,
                f"✅ أضفت <b>{html.escape(name)}</b> ({len(self.zip_sessions[chat_id])} ملف). أرسل المزيد أو /done",
            )
            return

        keyboard = inline_keyboard(
            [
                [("ℹ️ معلومات", "file:info"), ("📦 ضغط ZIP", "file:zip")],
                [("📂 فك ZIP", "file:unzip"), ("📄 تحويل نص إلى PDF", "file:pdf")],
            ]
        )
        self.reply(
            chat_id,
            f"📁 استلمت <b>{html.escape(name)}</b> — {files_human_size(destination.stat().st_size)}\nشنو بغيت تدير به؟",
            keyboard,
        )

    def handle_callback(self, callback: dict) -> None:
        callback_id = callback["id"]
        chat_id = int(callback["message"]["chat"]["id"])
        data = callback.get("data", "")
        self.tg.answer_callback(callback_id)
        if not self.allowed(chat_id):
            return
        try:
            if data == "news":
                self.send_latest_news(chat_id)
            elif data == "quran":
                self.reply(
                    chat_id,
                    "📖 <b>القرآن الكريم</b>\n/surah 36 — سورة يس\n/ayah 2:255 — آية الكرسي\n/audio 36 — تلاوة\n/qsearch الرحمة — بحث",
                )
            elif data == "adhkar":
                self.reply(chat_id, adhkar_category("morning"))
            elif data == "ai":
                self.reply(chat_id, "🤖 اكتب: /ai ما هو سؤالك؟")
            elif data == "files":
                self.reply(chat_id, "📁 أرسل لي ملفاً أو صورة، وسأعرض عليك خيارات الضغط والفك والتحويل.")
            elif data == "download":
                self.reply(chat_id, "⬇️ أرسل رابطاً عاماً، أو استعمل /download ثم الرابط.")
            elif data == "subscribe":
                self.subscribe(chat_id, "subscribers")
                self.reply(chat_id, "✅ تم الاشتراك في تنبيهات الأخبار.")
            elif data == "unsubscribe":
                self.unsubscribe(chat_id, "subscribers")
                self.reply(chat_id, "🔕 تم إلغاء الاشتراك.")
            elif data.startswith("dl:"):
                _, kind, url = data.split(":", 2)
                self.download(chat_id, url, audio_only=(kind == "audio"))
            elif data.startswith("file:"):
                self.file_action(chat_id, data.split(":", 1)[1])
        except Exception as exc:
            traceback.print_exc()
            self.reply(chat_id, f"⚠️ حدث خطأ: {html.escape(str(exc))}")

    def file_action(self, chat_id: int, action: str) -> None:
        path = self.last_files.get(chat_id)
        if not path or not path.exists():
            self.reply(chat_id, "أرسل ملفاً أولاً.")
            return
        if action == "info":
            self.reply(
                chat_id,
                f"ℹ️ <b>{html.escape(path.name)}</b>\nالحجم: {files_human_size(path.stat().st_size)}\nالنوع: {html.escape(path.suffix or 'غير معروف')}",
            )
        elif action == "zip":
            output = DATA / "out" / str(chat_id) / (path.stem + ".zip")
            files_make_zip([path], output)
            self.tg.send_file(chat_id, output, "📦 تم الضغط")
        elif action == "unzip":
            if path.suffix.lower() != ".zip":
                self.reply(chat_id, "هذا الملف ليس ZIP.")
                return
            extracted = files_extract_zip(path, DATA / "out" / str(chat_id) / f"extract-{int(time.time())}")
            if not extracted:
                self.reply(chat_id, "لم أجد ملفات داخل ZIP.")
            for item in extracted[:10]:
                if item.stat().st_size <= 49 * 1024 * 1024:
                    self.tg.send_file(chat_id, item)
        elif action == "pdf":
            if path.suffix.lower() not in {".txt", ".md", ".csv", ".json", ".log"}:
                self.reply(chat_id, "تحويل PDF متاح حالياً للملفات النصية فقط.")
                return
            text = path.read_text(encoding="utf-8", errors="replace")
            output = DATA / "out" / str(chat_id) / (path.stem + ".pdf")
            files_text_to_pdf(text, output)
            self.tg.send_file(chat_id, output, "📄 تم التحويل إلى PDF")

    def scheduler(self) -> None:
        config = news_load_config()
        interval = int(config.get("check_every_seconds", 300))
        tz = ZoneInfo(os.getenv("TIMEZONE", "Africa/Casablanca"))
        morning = os.getenv("ADHKAR_MORNING_TIME", "07:00")
        evening = os.getenv("ADHKAR_EVENING_TIME", "18:00")
        while True:
            try:
                groups = news_collect_new()
                subscribers = list(self.state.get("subscribers", []))
                for chat_id in subscribers:
                    for name, items in groups:
                        self.reply(int(chat_id), news_format_group(name, items))

                now = datetime.now(tz)
                current = now.strftime("%H:%M")
                today = now.strftime("%Y-%m-%d")
                for label, when, category in [
                    ("morning", morning, "morning"),
                    ("evening", evening, "evening"),
                ]:
                    marker = f"{today}-{label}"
                    if current == when and self.state.get("last_adhkar", {}).get(label) != marker:
                        for chat_id in self.state.get("adhkar_subscribers", []):
                            self.reply(int(chat_id), adhkar_category(category))
                        with LOCK:
                            self.state.setdefault("last_adhkar", {})[label] = marker
                            save_state(self.state)
            except Exception:
                traceback.print_exc()
            time.sleep(interval)

    def run(self) -> None:
        me = self.tg.api("getMe")
        print(f"Running @{me.get('username')}")
        threading.Thread(target=self.scheduler, daemon=True).start()
        offset = 0
        while True:
            try:
                updates = self.tg.api(
                    "getUpdates",
                    {"offset": offset, "timeout": 30, "allowed_updates": ["message", "callback_query"]},
                    timeout=40,
                )
                for update in updates:
                    offset = int(update["update_id"]) + 1
                    if "callback_query" in update:
                        self.handle_callback(update["callback_query"])
                        continue
                    message = update.get("message") or {}
                    chat_id = int((message.get("chat") or {}).get("id", 0))
                    if not chat_id or not self.allowed(chat_id):
                        continue
                    if message.get("document") or message.get("photo"):
                        self.handle_document(chat_id, message)
                    elif message.get("text"):
                        self.handle_text(chat_id, message["text"])
            except KeyboardInterrupt:
                raise
            except Exception:
                traceback.print_exc()
                time.sleep(5)


def load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


if __name__ == "__main__":
    load_dotenv()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN. Copy .env.example to .env and add your token.")
    Bot(token).run()
