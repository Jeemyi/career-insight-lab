import unittest
from legacy import parse_list, enrich, parse_deadline, parse_detail

class ParserTests(unittest.TestCase):
    def test_list(self):
        row='<table><tr><td>3</td><td>테스트 운용</td><td><a href="view.do?seq=41571">운용지원 신입 채용 (~12/1)</a></td><td></td><td>2026-11-30</td></tr></table>'
        job=enrich(parse_list(row)[0]); self.assertEqual(job['id'],'kofia-41571'); self.assertEqual(job['deadline'],'2026-12-01'); self.assertEqual(job['roles'],['운용지원'])
    def test_new_year(self):
        self.assertEqual(parse_deadline('~1/3','2026-12-30'),'2027-01-03')
        self.assertIsNone(parse_deadline('2026.1.1','2026-01-01'))
    def test_invalid(self):
        with self.assertRaises(ValueError): parse_list('<html>error</html>')
    def test_detail(self):
        html='<table><tr><th>회원사명</th><td>테스트</td><th>접수기간</th><td>2026-11-30 ~ 2026-12-04</td></tr><tr><th>사이트바로가기</th><td><a href="https://example.org/apply">apply</a></td></tr></table>'
        x=parse_detail(html,{'posted':'2026-11-30','url':'https://www.kofia.or.kr/brd/m_96/view.do?seq=1'})
        self.assertEqual(x['detail_deadline'],'2026-12-04'); self.assertEqual(x['apply_url'],'https://example.org/apply')
