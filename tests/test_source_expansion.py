import unittest
from datetime import date
from search_collect import build_prompt, seed_links, posting_link, convert, merge
from test_search_collect import BASE, TODAY, NOW, OFF

class SourceExpansionTests(unittest.TestCase):
    def test_prompt(self):
        prompt=build_prompt(date(2026,12,1), [OFF])
        for s in ('kofia.or.kr','kvca.or.kr','crefia.or.kr','한국리츠협회','South Korea','graduate','경력 우대', OFF, '2026-11-24','최대 40개'):
            self.assertIn(s,prompt)
        self.assertIn('텔레그램 및 그 미러는 검색/수집/출처 사용하지 않는다',prompt)
    def test_seed_dedup(self):
        self.assertEqual(seed_links(OFF+'\n'+OFF+'?utm_source=a'),[OFF])
        self.assertEqual(seed_links(''),[])
    def test_seed_invalid(self):
        for u in ('https://t.me/KrFinJobPostings','https://www.telegram.org/foo','https://127.0.0.1/a','https://example.com/a?token=abc','http://example.com/a','https://user:password@example.com/a','https://example.internal/foo'):
            with self.subTest(u=u), self.assertRaises(ValueError): seed_links(u)
    def test_seed_limit(self):
        with self.assertRaises(ValueError): seed_links(' '.join(OFF+str(i) for i in range(11)))
    def test_no_telegram_results(self):
        t='https://t.me/KrFinJobPostings/1'
        self.assertIsNone(convert(BASE|{'source_url':t}, {t,OFF},TODAY,NOW))
        self.assertEqual(convert(BASE|{'official_url':t}, {t,OFF},TODAY,NOW)['official_url'],'')
    def test_kvca_identity(self):
        a='https://www.kvca.or.kr/Program/user_board/listbody.html?po_no=3373&a_cd=7'
        b='https://kvca.or.kr/Program/user_board/listbody.html?po_no=3373&page=2'
        self.assertEqual(posting_link(a),posting_link(b))
        self.assertNotEqual(posting_link(a),posting_link(b.replace('3373','3374')))
    def test_cross_source_merge(self):
        a=convert(BASE,{OFF},TODAY,NOW)
        vc='https://www.kvca.or.kr/Program/user_board/listbody.html?po_no=3373'
        jobs, counts=merge({'jobs':[a]},{'jobs':[BASE|{'source_url':vc,'official_url':''}]},{vc},TODAY,NOW)
        self.assertEqual(len(jobs),1)
        self.assertEqual(jobs[0]['id'],a['id'])
        self.assertEqual(counts['new'],0)
