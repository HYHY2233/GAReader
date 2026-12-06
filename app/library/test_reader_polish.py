import copy
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from bs4 import BeautifulSoup
from django.conf import settings
from django.test import SimpleTestCase
from .production_kit.tools import gareader_toolkit as kit, equation_notes
from .standard_articles import render_body
from .templatetags.rating_display import star_width


class EquationNotesTests(SimpleTestCase):
    def setUp(self):
        with ZipFile(settings.ROOT/'app/resources/v5/zh_standard.gareader.zip') as z:
            self.files={name:z.read(name) for name in z.namelist()}
        self.article=json.loads(self.files['article.json'])
        self.equation=next(u for u in self.article['units'] if u['kind']=='equation')
        self.reference=copy.deepcopy(self.equation['source_refs'][0])

    def add_notes(self):
        self.article['version']='1.1'
        self.equation['equation_notes']={'summary':{'zh':'阅读解释，不是原文结论','basis':'explanation','source_refs':[]},
            'symbols':[{'symbol':'x','meaning_zh':'测试定义','unit':None,'basis':'source','source_refs':[self.reference]},
                       {'symbol':'C','meaning_zh':None,'unit':None,'basis':'unknown','source_refs':[]}]}

    def validate(self):
        self.files['article.json']=json.dumps(self.article,ensure_ascii=False).encode()
        return kit.validate_content(self.files)

    def test_old_package_remains_valid_and_has_no_added_help(self):
        self.validate();body,_=render_body(self.article)
        self.assertNotIn('equation-help',body)
        self.assertEqual(self.article['version'],'1.0')

    def test_optional_notes_preserve_original_math_number_and_ids(self):
        before=copy.deepcopy(self.equation)
        old_body,_=render_body(self.article)
        self.add_notes();self.validate();body,nav=render_body(self.article)
        old=BeautifulSoup(old_body,'html.parser');new=BeautifulSoup(body,'html.parser')
        uid='u-'+self.equation['id']
        self.assertEqual(str(old.find(id=uid)),str(new.find(id=uid)))
        self.assertEqual(self.equation['math'],before['math'])
        help=new.select_one('.equation-help');self.assertFalse(help.has_attr('open'))
        self.assertEqual(help['data-equation-for'],uid)
        self.assertIn('原文未定义',help.get_text());self.assertIn('阅读解释',help.get_text())
        self.assertEqual(nav['equations'][0]['id'],uid)

    def test_legacy_version_cannot_silently_accept_new_fields(self):
        self.add_notes();self.article['version']='1.0'
        with self.assertRaises(kit.Invalid):self.validate()

    def test_no_guessed_units_or_unknown_definitions(self):
        self.add_notes();symbol=self.equation['equation_notes']['symbols'][1]
        for update in [{'unit':'Pa'},{'meaning_zh':'猜测值'}]:
            original=copy.deepcopy(symbol);symbol.update(update)
            with self.assertRaises(kit.Invalid):self.validate()
            symbol.clear();symbol.update(original)

    def test_source_statements_need_real_reference_and_page(self):
        self.add_notes();symbol=self.equation['equation_notes']['symbols'][0]
        for refs in [[],[{**self.reference,'source_id':'missing'}],[{**self.reference,'page_index':999999}]]:
            symbol['source_refs']=refs
            with self.assertRaises(kit.Invalid):self.validate()

    def test_native_page_bounds_are_checked_even_if_declaration_is_null(self):
        self.add_notes()
        source=next(s for s in self.article['sources'] if s['id']==self.reference['source_id'])
        source['page_count']=None
        self.equation['equation_notes']['symbols'][0]['source_refs'][0]['page_index']=99
        media={source['path']:{'type':'pdf','index':{'pages':[{}]}}}
        with self.assertRaises(kit.Invalid):equation_notes.validate_media(self.article,media,kit.fail)

    def test_counts_lengths_and_unknown_keys_are_bounded(self):
        self.add_notes();base=copy.deepcopy(self.equation['equation_notes'])
        for change in [{'symbols':[base['symbols'][0]]*65},{'summary':{**base['summary'],'zh':'字'*1201}},{'coordinate_svg':'<svg/>'}]:
            self.equation['equation_notes']={**base,**change}
            with self.assertRaises(kit.Invalid):self.validate()

    def test_notes_cannot_be_attached_to_unrelated_paragraph(self):
        self.add_notes();self.equation['kind']='paragraph';self.equation.pop('math')
        with self.assertRaises(kit.Invalid):self.validate()

    def test_html_is_text_in_preview_and_site(self):
        self.add_notes();bad='<img src=x onerror=alert(1)>'
        self.equation['equation_notes']['symbols'][0].update(symbol=bad,meaning_zh=bad)
        self.validate();body,_=render_body(self.article);preview=kit.render(self.article,self.files,'')
        for text in [body,preview]:
            soup=BeautifulSoup(text,'html.parser');self.assertFalse(soup.select('[onerror]'))
            self.assertIn(bad,soup.select_one('.equation-help').get_text())

    def test_original_image_path_source_and_version_validation(self):
        self.add_notes();asset=next(u['asset']['path'] for u in self.article['units'] if u['kind']=='figure')
        self.equation['equation_original']={'path':asset,'source_refs':[self.reference]};self.validate()
        body,_=render_body(self.article);self.assertIn('equation-original',body)
        for path in ['../x.png','https://example.com/x.png','assets/missing.png','sources/original.pdf']:
            self.equation['equation_original']['path']=path
            with self.assertRaises(kit.Invalid):self.validate()

    def test_image_formula_keeps_table_without_invented_math(self):
        self.add_notes();figure=next(u for u in self.article['units'] if u['kind']=='figure')
        figure['equation_notes']=self.equation.pop('equation_notes');self.validate()
        body,_=render_body(self.article);soup=BeautifulSoup(body,'html.parser')
        self.assertFalse(soup.find(id='u-'+figure['id']).find('math'))
        self.assertTrue(soup.select_one('[data-equation-for="u-'+figure['id']+'"] table'))

    def test_precise_original_scale_star_width(self):
        for value,expected in [(4.04,'80.80'),(4.5,'90.00'),(5,'100.00'),(1,'20.00'),(None,'0'),('NaN','0')]:
            self.assertEqual(star_width(value),expected)

    def test_server_rejects_invalid_notes_before_native_decoder(self):
        from . import result_packages
        self.add_notes()
        self.equation['equation_notes']['symbols'][1]['unit']='invented'
        self.files['article.json']=json.dumps(self.article,ensure_ascii=False).encode()
        manifest=json.loads(self.files['manifest.json'])
        for entry in manifest['files']:
            entry['sha256']=kit.sha(self.files[entry['path']]);entry['bytes']=len(self.files[entry['path']])
        self.files['manifest.json']=json.dumps(manifest).encode()
        with tempfile.TemporaryDirectory(prefix='equation-notes-boundary-') as temp:
            folder=Path(temp)/'content';folder.mkdir()
            for name,data in self.files.items():
                target=folder/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
            with patch.object(result_packages,'inspect_media') as decoder:
                with self.assertRaises(result_packages.PackageError) as error:
                    result_packages.validate_result(folder,set(self.files),Path(temp)/'parser')
                self.assertEqual(error.exception.issue['code'],'EQUATION_NOTE_UNIT')
                decoder.assert_not_called()
