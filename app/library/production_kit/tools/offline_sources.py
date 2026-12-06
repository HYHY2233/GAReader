"""Run the shared native inventory in a disposable offline child process."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

def inspect_files(files):
    Invalid = SourceInspectionError
    with tempfile.TemporaryDirectory(prefix='gareader-source-check-') as directory:
        root = Path(directory)
        entries = []
        for name in files:
            if name.startswith(('sources/', 'assets/')):
                target = root/(str(len(entries))+Path(name).suffix)
                target.write_bytes(files[name])
                entries.append({'key': name, 'file': target.name})
        (root/'request.json').write_text(json.dumps(entries), encoding='utf-8')
        try:
            result = subprocess.run([sys.executable, '-I', '-B', str(Path(__file__).resolve()), str(root)],
                                    capture_output=True, timeout=120,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            response = root/'response.json'
            if result.returncode or not response.is_file() or response.stat().st_size > 100*1024**2:
                raise Invalid('SOURCE_PARSE: 来源原生检查未完成（NOT_RUN）；请检查依赖和原文件。')
            value = json.loads(response.read_text(encoding='utf-8'))
        except subprocess.TimeoutExpired as error:
            raise Invalid('SOURCE_PARSE: 来源原生检查超过 120 秒，未完成（NOT_RUN）。') from error
        if not value['ok']:
            raise Invalid(value['error'])
        return value['items']

def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tools.source_media import pdf_info, docx_info, image_info
    root = Path(sys.argv[1])
    try:
        items = {}
        for entry in json.loads((root/'request.json').read_text(encoding='utf-8')):
            path = root/entry['file']
            inspect = {'.pdf': pdf_info, '.docx': docx_info}.get(path.suffix.lower(), image_info)
            items[entry['key']] = inspect(path)
        value = {'ok': True, 'items': items}
    except ImportError:
        value = {'ok': False, 'error': 'DEPENDENCY: 来源检查未执行（NOT_RUN）。请在隔离环境安装本制作包 requirements.txt。'}
    except Exception as error:
        value = {'ok': False, 'error': 'SOURCE_PARSE: '+str(error)[:400]}
    (root/'response.json').write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')

class SourceInspectionError(ValueError):
    pass

if __name__ == '__main__':
    main()
