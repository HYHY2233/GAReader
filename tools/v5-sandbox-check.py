"""Real Windows and Linux isolation checks using only demo fixtures."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
import socket
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'app'))
from library.media_sandbox import inspect_media, SandboxError


def main():
    scratch = ROOT/'test-runs/v5/sandbox-check'
    scratch.mkdir(parents=True, exist_ok=True)
    sentinel = scratch/'outside-sandbox.txt'
    sentinel.write_text('isolation-test-only', encoding='utf-8')
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        server.listen(1)
        server.settimeout(3)
        with socket.create_connection(server.getsockname(), timeout=3):
            control, _ = server.accept()
            control.close()
        probe = {'outside_file': str(sentinel), 'port': server.getsockname()[1]}
        if sys.platform == 'linux':
            probe['host_network_namespace'] = os.readlink('/proc/self/ns/net')
        result = inspect_media({}, scratch/'jobs', probe=probe)
        with socket.create_connection(server.getsockname(), timeout=3):
            control, _ = server.accept()
            control.close()
    checks = result['probe']
    (ROOT/'evidence/v5').mkdir(parents=True, exist_ok=True)
    (ROOT/'evidence/v5/parser-probe.json').write_text(json.dumps(checks, indent=2), encoding='utf-8')
    print(json.dumps(checks), flush=True)
    expected = ['outside_read_blocked', 'network_blocked', 'child_process_blocked', 'no_capabilities']
    if sys.platform == 'linux':
        expected.extend(['input_write_blocked', 'separate_network_namespace', 'no_new_privileges'])
    else:
        expected.append('is_appcontainer')
    assert all(checks.get(key) is True for key in expected), checks
    fixtures = scratch/'fixtures'
    fixtures.mkdir(exist_ok=True)
    inputs = {}
    with ZipFile(ROOT/'app/resources/v5/zh_standard.gareader.zip') as archive:
        for name in ['sources/original.pdf', 'sources/original.docx', 'assets/figure-001.png']:
            dest = fixtures/Path(name).name
            dest.write_bytes(archive.read(name))
            inputs[name] = dest
    try:
        result = inspect_media(inputs, scratch/'jobs')
    except SandboxError as error:
        print(json.dumps(getattr(error, 'diagnostic', {}), ensure_ascii=False), flush=True)
        raise
    counts = {key: {k: v for k, v in info.items() if k not in {'index', 'text'}}
              for key, info in result['items'].items()}
    # Independent data roots still share interpreter/code ACLs. Run genuine
    # native parsing concurrently to exercise the user-wide serialization.
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(inspect_media, inputs, scratch/f'concurrent-{index}')
                   for index in range(2)]
        concurrent = [future.result()['items'] for future in pending]
    assert all({key: value['sha256'] for key, value in items.items()} ==
               {key: value['sha256'] for key, value in result['items'].items()}
               for items in concurrent)
    evidence = {'time': datetime.now(timezone.utc).isoformat(),
                'isolation': checks, 'media': counts,
                'concurrent_separate_roots': {'status': 'PASS', 'jobs': len(concurrent)}}
    (ROOT/'evidence/v5').mkdir(parents=True, exist_ok=True)
    (ROOT/'evidence/v5/parser-isolation.json').write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
