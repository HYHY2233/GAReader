"""Fixed parser entry point. Invoked only inside media_sandbox's OS container."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata
import xml.etree.ElementTree as ET
from zipfile import ZipFile, BadZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, sys.argv[2])

from production_kit.tools.source_media import image_info, docx_info
from production_kit.tools.source_media import pdf_info as pdf_inventory


def pdf_info(path):
    from pdf_index import extract
    details = pdf_inventory(path)
    index = extract(path)
    for page, inventory in zip(index['pages'], details['index']['pages']):
        page.update({key: inventory[key] for key in ('image_count', 'large_image_count', 'needs_ocr_review')})
    details['index'] = index
    return details


def isolation_probe(config):
    if sys.platform == 'linux':
        return linux_isolation_probe(config)
    import ctypes as C
    from ctypes import wintypes as W
    import socket
    import subprocess
    result = {}
    try:
        Path(config['outside_file']).read_bytes()
        result['outside_read_blocked'] = False
    except PermissionError:
        result['outside_read_blocked'] = True
    try:
        with socket.create_connection(('127.0.0.1', config['port']), timeout=2):
            result['network_blocked'] = False
    except OSError as error:
        result['network_blocked'] = True
        result['network_error'] = {
            'type': type(error).__name__, 'winerror': getattr(error, 'winerror', None),
            'errno': error.errno,
        }
    try:
        subprocess.run([sys.executable, '-I', '-c', 'pass'], timeout=3, check=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        result['child_process_blocked'] = False
    except (OSError, subprocess.SubprocessError):
        result['child_process_blocked'] = True
    kernel, advapi = C.WinDLL('kernel32'), C.WinDLL('advapi32')
    kernel.GetCurrentProcess.restype = W.HANDLE
    advapi.OpenProcessToken.argtypes = [W.HANDLE, W.DWORD, C.POINTER(W.HANDLE)]
    advapi.GetTokenInformation.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)]
    token, is_container, size = W.HANDLE(), W.DWORD(), W.DWORD()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, C.byref(token)):
        raise ValueError('隔离状态不可读取。')
    try:
        if not advapi.GetTokenInformation(token, 29, C.byref(is_container), C.sizeof(is_container), C.byref(size)):
            raise ValueError('隔离状态不可读取。')
        result['is_appcontainer'] = bool(is_container.value)
        advapi.GetTokenInformation(token, 30, None, 0, C.byref(size))
        capabilities = C.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 30, capabilities, size.value, C.byref(size)):
            raise ValueError('隔离能力不可读取。')
        result['no_capabilities'] = W.DWORD.from_buffer(capabilities).value == 0
    finally:
        kernel.CloseHandle.argtypes = [W.HANDLE]
        kernel.CloseHandle(token)
    return result


def linux_isolation_probe(config):
    import socket
    import subprocess

    result = {}
    try:
        Path(config['outside_file']).read_bytes()
        result['outside_read_blocked'] = False
    except (FileNotFoundError, PermissionError):
        result['outside_read_blocked'] = True
    try:
        with socket.create_connection(('127.0.0.1', config['port']), timeout=2):
            result['network_blocked'] = False
    except OSError:
        result['network_blocked'] = True
    result['separate_network_namespace'] = (
        os.readlink('/proc/self/ns/net') != config['host_network_namespace']
    )
    try:
        with Path('/work/input/request.json').open('ab'):
            result['input_write_blocked'] = False
    except OSError:
        result['input_write_blocked'] = True
    try:
        subprocess.run([sys.executable, '-I', '-c', 'pass'], timeout=3, check=True)
        result['child_process_blocked'] = False
    except BlockingIOError:
        result['child_process_blocked'] = True
    status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
    result['no_capabilities'] = int(status['CapEff'], 16) == 0
    result['no_new_privileges'] = int(status['NoNewPrivs']) == 1
    return result


def main():
    folder = Path(sys.argv[1])
    current = 'initialization'
    try:
        request = json.loads((folder/'input/request.json').read_text(encoding='utf-8'))
        items = {}
        for entry in request['items']:
            current = entry['file']
            path = folder/'input'/entry['file']
            if path.suffix == '.pdf':
                items[entry['key']] = pdf_info(path)
            elif path.suffix == '.docx':
                items[entry['key']] = docx_info(path)
            else:
                items[entry['key']] = image_info(path)
        result = {'ok': True, 'items': items}
        if request.get('probe'):
            result['probe'] = isolation_probe(request['probe'])
    except Exception as error:
        # Do not disclose native exceptions containing paths or input text.
        message = str(error) if isinstance(error, ValueError) and re.search('[\u4e00-\u9fff]', str(error)) else '原文件损坏、加密或解析不受支持。'
        result = {'ok': False, 'error': message[:300],
                  'diagnostic': {'type': type(error).__name__, 'file': current, 'reason': str(error)[:400]}}
    payload = json.dumps(result, ensure_ascii=False, separators=(',', ':'))
    if sys.platform == 'linux':
        sys.stdout.write(payload)
    else:
        (folder/'output/response.json').write_text(payload, encoding='utf-8')


if __name__ == '__main__':
    main()
