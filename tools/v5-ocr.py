"""Read only three raster scan pages through the installed Windows OCR engine.

This acceptance tool is independent of the web application. It does not read
article.json, DOCX, sample answers, or a PDF text layer. API references:
https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr.ocrengine
https://pywinrt.readthedocs.io/en/stable/types.html
"""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapDecoder
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage import StorageFile


async def recognize(folder, output):
    paths=sorted(folder.glob('page-*.png'))
    if len(paths)!=3:
        raise ValueError('Exactly three rendered scan pages are required.')
    engine=OcrEngine.try_create_from_language(Language('zh-Hans-CN'))
    if engine is None:
        raise RuntimeError('The installed Windows OCR engine does not support Simplified Chinese.')
    pages=[]
    for index,path in enumerate(paths):
        file=await StorageFile.get_file_from_path_async(str(path.resolve()))
        stream=await file.open_read_async()
        bitmap=None
        try:
            decoder=await BitmapDecoder.create_async(stream)
            bitmap=await decoder.get_software_bitmap_async()
            if max(bitmap.pixel_width,bitmap.pixel_height)>OcrEngine.max_image_dimension:
                raise ValueError('Image exceeds the Windows OCR size limit.')
            result=await engine.recognize_async(bitmap)
            lines=[{'text':line.text,'words':[
                {'text':word.text,'x':word.bounding_rect.x,'y':word.bounding_rect.y,
                 'width':word.bounding_rect.width,'height':word.bounding_rect.height}
                for word in line.words]} for line in result.lines]
            pages.append({'page_index':index,'image':path.name,
                'image_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                'width':bitmap.pixel_width,'height':bitmap.pixel_height,'text':result.text,'lines':lines})
            print(f'Recognized scan page {index+1}: {len(lines)} lines.',flush=True)
        finally:
            if bitmap: bitmap.close()
            stream.close()
    output.write_text(json.dumps({'engine':'Windows.Media.Ocr','language':engine.recognizer_language.language_tag,
        'timestamp':datetime.now(timezone.utc).isoformat(),'pages':pages,
        'input_contract':'Only the three page-*.png images were read; no source answer or text layer.'},
        ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--input-dir',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    asyncio.run(recognize(args.input_dir,args.output))
