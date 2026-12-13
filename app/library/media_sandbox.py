"""Isolated file parsing with Windows AppContainer or Linux Bubblewrap.

The worker receives a private copy of the current input and the runtime needed
to parse it. There is no unsandboxed fallback. Microsoft API reference:
https://learn.microsoft.com/windows/win32/secauthz/implementing-an-appcontainer
"""
from __future__ import annotations

import contextlib
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time


class SandboxError(RuntimeError):
    pass


_MAX_RESPONSE = 100 * 1024**2


def _inside(path, root):
    path, root = Path(path).resolve(), Path(root).resolve()
    if path == root or not path.is_relative_to(root):
        raise SandboxError('解析临时路径不合法。')
    return path


def _acl(path, *arguments):
    result = subprocess.run(
        ['icacls.exe', str(path), *arguments], capture_output=True, timeout=60,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    if result.returncode:
        raise SandboxError('无法配置文件解析隔离权限；未启用非隔离处理。')


def _windows_worker(argv, job_dir, code_roots, timeout):
    if os.name != 'nt':
        raise SandboxError('当前平台尚未配置文件解析沙箱；不能在普通进程中解析原文件。')

    class STARTUPINFO(C.Structure):
        _fields_ = [
            ('cb', W.DWORD), ('lpReserved', W.LPWSTR), ('lpDesktop', W.LPWSTR),
            ('lpTitle', W.LPWSTR), ('dwX', W.DWORD), ('dwY', W.DWORD),
            ('dwXSize', W.DWORD), ('dwYSize', W.DWORD),
            ('dwXCountChars', W.DWORD), ('dwYCountChars', W.DWORD),
            ('dwFillAttribute', W.DWORD), ('dwFlags', W.DWORD),
            ('wShowWindow', W.WORD), ('cbReserved2', W.WORD),
            ('lpReserved2', C.POINTER(W.BYTE)), ('hStdInput', W.HANDLE),
            ('hStdOutput', W.HANDLE), ('hStdError', W.HANDLE),
        ]

    class STARTUPINFOEX(C.Structure):
        _fields_ = [('StartupInfo', STARTUPINFO), ('lpAttributeList', C.c_void_p)]

    class PROCESS_INFORMATION(C.Structure):
        _fields_ = [('hProcess', W.HANDLE), ('hThread', W.HANDLE),
                    ('dwProcessId', W.DWORD), ('dwThreadId', W.DWORD)]

    class SECURITY_CAPABILITIES(C.Structure):
        _fields_ = [('AppContainerSid', C.c_void_p), ('Capabilities', C.c_void_p),
                    ('CapabilityCount', W.DWORD), ('Reserved', W.DWORD)]

    class BASIC_LIMITS(C.Structure):
        _fields_ = [
            ('PerProcessUserTimeLimit', C.c_longlong),
            ('PerJobUserTimeLimit', C.c_longlong), ('LimitFlags', W.DWORD),
            ('MinimumWorkingSetSize', C.c_size_t), ('MaximumWorkingSetSize', C.c_size_t),
            ('ActiveProcessLimit', W.DWORD), ('Affinity', C.c_size_t),
            ('PriorityClass', W.DWORD), ('SchedulingClass', W.DWORD),
        ]

    class IO_COUNTERS(C.Structure):
        _fields_ = [(name, C.c_ulonglong) for name in [
            'ReadOperationCount', 'WriteOperationCount', 'OtherOperationCount',
            'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount']]

    class EXTENDED_LIMITS(C.Structure):
        _fields_ = [
            ('BasicLimitInformation', BASIC_LIMITS), ('IoInfo', IO_COUNTERS),
            ('ProcessMemoryLimit', C.c_size_t), ('JobMemoryLimit', C.c_size_t),
            ('PeakProcessMemoryUsed', C.c_size_t), ('PeakJobMemoryUsed', C.c_size_t),
        ]

    kernel = C.WinDLL('kernel32', use_last_error=True)
    userenv = C.WinDLL('userenv', use_last_error=True)
    advapi = C.WinDLL('advapi32', use_last_error=True)
    userenv.CreateAppContainerProfile.argtypes = [
        W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_void_p, W.DWORD, C.POINTER(C.c_void_p)]
    userenv.CreateAppContainerProfile.restype = C.c_long
    userenv.DeriveAppContainerSidFromAppContainerName.argtypes = [W.LPCWSTR, C.POINTER(C.c_void_p)]
    userenv.DeriveAppContainerSidFromAppContainerName.restype = C.c_long
    userenv.DeleteAppContainerProfile.argtypes = [W.LPCWSTR]
    userenv.DeleteAppContainerProfile.restype = C.c_long
    advapi.ConvertSidToStringSidW.argtypes = [C.c_void_p, C.POINTER(W.LPWSTR)]
    advapi.ConvertSidToStringSidW.restype = W.BOOL
    advapi.FreeSid.argtypes = [C.c_void_p]
    kernel.LocalFree.argtypes = [C.c_void_p]
    kernel.InitializeProcThreadAttributeList.argtypes = [
        C.c_void_p, W.DWORD, W.DWORD, C.POINTER(C.c_size_t)]
    kernel.UpdateProcThreadAttribute.argtypes = [
        C.c_void_p, W.DWORD, C.c_size_t, C.c_void_p, C.c_size_t, C.c_void_p, C.c_void_p]
    kernel.DeleteProcThreadAttributeList.argtypes = [C.c_void_p]
    kernel.CreateProcessW.argtypes = [
        W.LPCWSTR, W.LPWSTR, C.c_void_p, C.c_void_p, W.BOOL, W.DWORD,
        C.c_void_p, W.LPCWSTR, C.POINTER(STARTUPINFOEX), C.POINTER(PROCESS_INFORMATION)]
    kernel.CreateProcessW.restype = W.BOOL
    kernel.CreateJobObjectW.argtypes = [C.c_void_p, W.LPCWSTR]
    kernel.CreateJobObjectW.restype = W.HANDLE
    kernel.SetInformationJobObject.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
    kernel.ResumeThread.argtypes = [W.HANDLE]
    kernel.ResumeThread.restype = W.DWORD
    kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    kernel.WaitForSingleObject.restype = W.DWORD
    kernel.GetExitCodeProcess.argtypes = [W.HANDLE, C.POINTER(W.DWORD)]
    kernel.TerminateProcess.argtypes = [W.HANDLE, W.UINT]
    kernel.TerminateJobObject.argtypes = [W.HANDLE, W.UINT]
    kernel.CloseHandle.argtypes = [W.HANDLE]

    def checked(result, step):
        if not result:
            raise SandboxError(f'文件解析隔离启动失败（{step}，{C.get_last_error()}）。')
        return result

    # The user-wide lock in inspect_media serializes ACL changes even when
    # separate data directories/checkouts share the same Python runtime.
    # A new profile prevents writable state surviving between documents.
    profile = 'GAReader.Parser.' + hashlib.sha256(str(job_dir).encode()).hexdigest()[:24]
    sid, sid_text = C.c_void_p(), W.LPWSTR()
    process = PROCESS_INFORMATION()
    job = None
    attributes = None
    grants = []
    profile_created = False
    try:
        hr = userenv.CreateAppContainerProfile(
            profile, 'GAReader file parser', 'Isolated local document inspection',
            None, 0, C.byref(sid))
        if hr != 0:
            raise SandboxError(f'无法创建文件解析沙箱（{hr & 0xffffffff:08x}）。')
        profile_created = True
        checked(advapi.ConvertSidToStringSidW(sid, C.byref(sid_text)), 'sid')
        principal = '*' + sid_text.value

        # Grant only the explicitly selected input and output, never DATA_DIR.
        for path in [*code_roots, job_dir, job_dir/'input']:
            grants.append(path)
            _acl(path, '/grant', principal + ':(OI)(CI)(RX)', '/Q')
        grants.append(job_dir/'output')
        _acl(job_dir/'output', '/grant', principal + ':(OI)(CI)(M)', '/Q')
        _acl(job_dir/'output', '/setintegritylevel', '(OI)(CI)L', '/Q')

        size = C.c_size_t()
        kernel.InitializeProcThreadAttributeList(None, 1, 0, C.byref(size))
        attribute_buffer = C.create_string_buffer(size.value)
        attributes = C.cast(attribute_buffer, C.c_void_p)
        checked(kernel.InitializeProcThreadAttributeList(attributes, 1, 0, C.byref(size)), 'attributes')
        capabilities = SECURITY_CAPABILITIES(sid, None, 0, 0)  # No network or library capabilities.
        checked(kernel.UpdateProcThreadAttribute(
            attributes, 0, 0x20009, C.byref(capabilities), C.sizeof(capabilities), None, None),
            'capabilities')
        startup = STARTUPINFOEX()
        startup.StartupInfo.cb = C.sizeof(startup)
        startup.lpAttributeList = attributes
        startup.StartupInfo.dwFlags = 1  # STARTF_USESHOWWINDOW
        startup.StartupInfo.wShowWindow = 0

        job = checked(kernel.CreateJobObjectW(None, None), 'job')
        limits = EXTENDED_LIMITS()
        limits.BasicLimitInformation.LimitFlags = 0x2 | 0x8 | 0x100 | 0x400 | 0x2000
        limits.BasicLimitInformation.PerProcessUserTimeLimit = 60 * 10_000_000
        limits.BasicLimitInformation.ActiveProcessLimit = 1
        limits.ProcessMemoryLimit = 768 * 1024**2
        checked(kernel.SetInformationJobObject(job, 9, C.byref(limits), C.sizeof(limits)), 'limits')
        ui_limits = W.DWORD(0xff)
        checked(kernel.SetInformationJobObject(job, 4, C.byref(ui_limits), C.sizeof(ui_limits)), 'ui')
        env = {
            'SystemRoot': os.environ.get('SystemRoot', r'C:\Windows'),
            'WINDIR': os.environ.get('SystemRoot', r'C:\Windows'),
            # Windows needs LOCALAPPDATA to initialize the lowbox profile.
            # It does not grant the child access to the host's AppData.
            'LOCALAPPDATA': os.environ['LOCALAPPDATA'],
            'USERPROFILE': os.environ['USERPROFILE'],
            'TEMP': str(job_dir/'output'), 'TMP': str(job_dir/'output'),
            'PYTHONUTF8': '1',
        }
        environment = C.create_unicode_buffer('\0'.join(f'{k}={v}' for k, v in sorted(env.items()))+'\0\0')
        command = C.create_unicode_buffer(subprocess.list2cmdline(argv))
        flags = 0x80000 | 0x400 | 0x4 | 0x08000000  # extended, unicode env, suspended, no window
        checked(kernel.CreateProcessW(
            argv[0], command, None, None, False, flags, environment, str(job_dir),
            C.byref(startup), C.byref(process)), 'process')
        checked(kernel.AssignProcessToJobObject(job, process.hProcess), 'assignment')
        if kernel.ResumeThread(process.hThread) == 0xffffffff:
            raise SandboxError('无法运行隔离解析进程。')
        deadline = time.monotonic()+timeout
        while True:
            result = kernel.WaitForSingleObject(process.hProcess, 250)
            total = count = 0
            for entry in (job_dir/'output').rglob('*'):
                count += 1
                if entry.is_symlink() or entry.is_junction():
                    raise SandboxError('解析输出含不允许的链接。')
                if entry.is_file(): total += entry.stat().st_size
                if count > 1000 or total > 100*1024**2:
                    raise SandboxError('解析输出超过文件数量或磁盘限额。')
            if result == 0: break
            if result != 258 or time.monotonic() >= deadline:
                raise SandboxError('文件解析超时或达到资源上限。')
        exit_code = W.DWORD()
        checked(kernel.GetExitCodeProcess(process.hProcess, C.byref(exit_code)), 'exit')
        if exit_code.value != 0:
            raise SandboxError(f'隔离解析未完成（{exit_code.value:08x}）；原文件可能损坏或超过处理上限。')
    finally:
        cleanup_error = None
        # Kill any surviving process before revoking access or deleting input.
        if process.hProcess:
            kernel.TerminateProcess(process.hProcess, 1)
            kernel.WaitForSingleObject(process.hProcess, 5000)
        if job:
            kernel.TerminateJobObject(job, 1)
            kernel.CloseHandle(job)
        for handle in [process.hThread, process.hProcess]:
            if handle:
                kernel.CloseHandle(handle)
        if attributes:
            kernel.DeleteProcThreadAttributeList(attributes)
        if sid_text.value:
            for path in reversed(grants):
                try:
                    _acl(path, '/remove:g', '*' + sid_text.value, '/Q')
                except SandboxError as error:
                    cleanup_error = error
            kernel.LocalFree(C.cast(sid_text, C.c_void_p))
        if sid:
            advapi.FreeSid(sid)
        if profile_created:
            delete_result = userenv.DeleteAppContainerProfile(profile)
            if delete_result != 0 and cleanup_error is None:
                cleanup_error = SandboxError(f'无法清理本次 AppContainer 配置（{delete_result & 0xffffffff:08x}）。')
        if cleanup_error:
            raise SandboxError('隔离解析的临时授权或沙箱配置清理失败，请先检查本机环境。') from cleanup_error


def _linux_worker(library, job_dir, timeout):
    bwrap = Path('/usr/bin/bwrap')
    prlimit = Path('/usr/bin/prlimit')
    setpriv = Path('/usr/bin/setpriv')
    if os.geteuid() == 0:
        raise SandboxError('Linux 文件解析服务须使用普通系统账号运行。')
    if not all(path.is_file() for path in (bwrap, prlimit, setpriv)):
        raise SandboxError('服务器尚未安装 Linux 文件解析沙箱。请联系管理员。')

    executable = Path(getattr(sys, '_base_executable', sys.executable)).resolve()
    if executable.parent not in {Path('/usr/bin'), Path('/usr/local/bin')}:
        raise SandboxError('Linux 文件解析服务须使用发行版或 /usr/local 安装的 Python。')
    packages = Path(sysconfig.get_path('platlib')).resolve()
    # The HTTPS service may inherit CAP_NET_BIND_SERVICE. Clear inherited
    # privileges only for the sandbox launcher; Bubblewrap expects none.
    command = [
        str(setpriv), '--inh-caps=-all', '--ambient-caps=-all', '--no-new-privs', '--',
        str(bwrap), '--unshare-user', '--disable-userns', '--unshare-pid',
        '--unshare-net', '--unshare-ipc', '--unshare-uts', '--cap-drop', 'ALL',
        '--new-session', '--die-with-parent', '--clearenv',
        '--setenv', 'LANG', 'C.UTF-8', '--setenv', 'HOME', '/tmp',
        '--setenv', 'PATH', '/usr/bin', '--setenv', 'TMPDIR', '/tmp',
        '--dev', '/dev', '--proc', '/proc', '--size', str(32 * 1024**2), '--tmpfs', '/tmp',
        '--ro-bind', str(executable), str(executable),
        '--ro-bind', str(prlimit), str(prlimit),
        '--ro-bind', str(packages), '/deps', '--ro-bind', str(library), '/parser',
        '--ro-bind', str(job_dir/'input'), '/work/input',
    ]
    runtime_dirs = ['/lib', '/lib64', '/usr/lib', '/usr/lib64', '/usr/share/fonts', '/etc/fonts']
    if executable.parent == Path('/usr/local/bin'):
        runtime_dirs.append('/usr/local/lib')
    for directory in runtime_dirs:
        command.extend(['--ro-bind-try', directory, directory])
    command.extend([
        '--chdir', '/work', '--remount-ro', '/', '--',
        str(prlimit), f'--as={768 * 1024**2}', '--cpu=60',
        f'--fsize={_MAX_RESPONSE}', '--nproc=1', '--nofile=64', '--core=0', '--',
        str(executable), '-I', '-S', '-B', '-X', 'utf8', '/parser/media_worker.py', '/work', '/deps',
    ])
    # Give the worker just a bounded response descriptor. The host output folder
    # stays outside its mount namespace.
    with tempfile.TemporaryFile(dir=job_dir/'output') as output:
        try:
            process = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=output,
                                     stderr=subprocess.DEVNULL, timeout=timeout, close_fds=True,
                                     env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'})
        except subprocess.TimeoutExpired as error:
            raise SandboxError('文件解析超过时间上限。') from error
        except OSError as error:
            raise SandboxError('无法启动 Linux 文件解析沙箱。请联系管理员。') from error
        if process.returncode:
            raise SandboxError('Linux 隔离解析未完成。请确认服务器沙箱可用、文件未超过处理上限。')
        output.seek(0)
        return output.read(_MAX_RESPONSE + 1)


@contextlib.contextmanager
def _parser_lock(directory):
    import portalocker

    # icacls updates shared runtime ACLs with read/modify/write operations.
    # A lock in an individual staging directory cannot protect those updates.
    lock = portalocker.Lock(str(directory/'gareader-media-parser.lock'),
                            mode='a+b', timeout=150)
    try:
        lock.acquire()
    except portalocker.exceptions.LockException as error:
        raise SandboxError('原文件解析正在处理其它任务，请稍后重试。') from error
    try:
        yield
    finally:
        lock.release()


def inspect_media(paths, scratch_root, *, probe=None, timeout=120):
    """Inspect copied media in an OS sandbox; return only bounded JSON data.

    paths maps safe caller-assigned ids to Path objects. The worker receives no
    original user file paths, configuration or credentials. probe is used only
    by local isolation tests, never populated from an HTTP request.
    """
    scratch_root = Path(scratch_root).resolve()
    scratch_root.mkdir(parents=True, exist_ok=True)
    lock_dir = Path(tempfile.gettempdir()) if os.name == 'nt' else scratch_root
    with _parser_lock(lock_dir):
        job_dir = _inside(Path(tempfile.mkdtemp(prefix='parse-', dir=scratch_root)), scratch_root)
        try:
            (job_dir/'input').mkdir()
            (job_dir/'output').mkdir()
            items = []
            for index, (key, source) in enumerate(paths.items()):
                source = Path(source)
                suffix = source.suffix.lower()
                if suffix not in {'.pdf', '.docx', '.png', '.jpg', '.jpeg', '.webp'}:
                    raise SandboxError('不支持的原文件或图像类型。')
                name = f'file-{index}{suffix}'
                shutil.copyfile(source, job_dir/'input'/name)
                items.append({'key': key, 'file': name})
            config = {'items': items, 'probe': probe}
            (job_dir/'input/request.json').write_text(json.dumps(config), encoding='utf-8')
            library = Path(__file__).resolve().parent
            if sys.platform == 'linux':
                raw = _linux_worker(library, job_dir, timeout)
            elif os.name == 'nt':
                # The venv launcher starts a second process on Windows. Run the
                # underlying interpreter so the Job Object permits no children.
                executable = getattr(sys, '_base_executable', sys.executable)
                site_packages = Path(sys.prefix)/'Lib/site-packages'
                argv = [executable, '-I', '-B', str(library/'media_worker.py'),
                        str(job_dir), str(site_packages)]
                code_roots = list(dict.fromkeys([
                    Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve(), library,
                ]))
                _windows_worker(argv, job_dir, code_roots, timeout)
                output = job_dir/'output/response.json'
                if not output.is_file() or output.stat().st_size > _MAX_RESPONSE:
                    raise SandboxError('隔离解析未返回有效结果。')
                raw = output.read_bytes()
            else:
                raise SandboxError('当前平台尚未配置文件解析沙箱。')
            if not raw or len(raw) > _MAX_RESPONSE:
                raise SandboxError('隔离解析未返回有效结果。')
            try:
                result = json.loads(raw)
            except (ValueError, RecursionError) as error:
                raise SandboxError('隔离解析未返回有效结果。') from error
            if not isinstance(result, dict):
                raise SandboxError('隔离解析未返回有效结果。')
            if not result.get('ok'):
                error = SandboxError(result.get('error', '原文件解析失败。')[:300])
                error.diagnostic = result.get('diagnostic', {})
                raise error
            return result
        finally:
            shutil.rmtree(_inside(job_dir, scratch_root))
