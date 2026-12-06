#!/usr/bin/env python3
"""Make one task ZIP from an approved toolkit and ONE PDF/DOCX. No AI is launched."""
from pathlib import Path
import argparse, hashlib, json, zipfile, uuid, stat
import document_profiles
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__);p.add_argument('input',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
if not a.input.is_file() or a.input.is_symlink():p.error('Input must be a regular file.')
if a.input.suffix.lower() not in {'.pdf','.docx'}:p.error('Only PDF and DOCX are supported.')
if a.input.stat().st_size>150*1024*1024:p.error('Input exceeds 150 MiB.')
if a.output.exists():p.error('Output exists; choose another name.')
raw=a.input.read_bytes()
if (a.input.suffix.lower()=='.pdf' and not raw.startswith(b'%PDF-')) or (a.input.suffix.lower()=='.docx' and not raw.startswith(b'PK')):p.error('Input signature does not match extension.')
name='input/original'+a.input.suffix.lower()
task={'task_type':'gareader.production-task','kit_version':'1.3.0-equation-notes','tag_vocabulary':{'path':'rules/tag-vocabulary.json','version':'2026.10.1','max_tags':5},'task_id':str(uuid.uuid4()),'entrypoint':'START_HERE.md','request':'请按压缩包内的说明处理论文，返回可上传 GAReader 的成品 ZIP。','language_hint':'auto','scope':'full','inputs':[{'path':name,'original_filename':a.input.name,'sha256':hashlib.sha256(raw).hexdigest(),'role':'primary'}]}
profile_file = ROOT/'document-profile.json'
kind = json.loads(profile_file.read_text('utf-8'))['document_type'] if profile_file.is_file() else 'paper'
task.update(kit_version=document_profiles.VERSION, document_type=kind, translation_profile=document_profiles.profile(kind),
            request=(ROOT/'TASK_START.txt').read_text('utf-8').strip())
a.output.parent.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(a.output,'w',zipfile.ZIP_DEFLATED) as z:
 for file in sorted(ROOT.rglob('*')):
  if file.is_symlink():p.error('Toolkit contains a symlink.')
  if not file.is_file() or '__pycache__' in file.parts or file.suffix=='.pyc':continue
  rel=file.relative_to(ROOT).as_posix()
  if rel.startswith(('input/','work/','output/')):continue
  z.write(file,rel)
 z.writestr('task.json',json.dumps(task,ensure_ascii=False,indent=2)+'\n');z.writestr(name,raw)
print(json.dumps({'task_zip':str(a.output),'source_sha256':task['inputs'][0]['sha256'],'ai_launched':False},ensure_ascii=False,indent=2))
