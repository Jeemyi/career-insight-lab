import unittest
from posting_reader import validate_page,extract_page,PostingError,same_heading

class PostingReaderTests(unittest.TestCase):
    def test_allow(self):
        self.assertEqual(validate_page('https://www.kofia.or.kr/brd/m_96/view.do?seq=123')[1],'kofia')
        self.assertEqual(validate_page('https://www.trustonasset.com/?p=55526')[1],'truston')
    def test_reject(self):
        for u in ('https://127.0.0.1/a','https://www.kofia.or.kr.evil.org/brd/m_96/view.do?seq=123','https://www.kofia.or.kr/brd/m_96/list.do','https://www.trustonasset.com/?cat=61','https://www.kofia.or.kr:8080/brd/m_96/view.do?seq=1','https://www.kofia.or.kr/brd/m_96/view.do?seq=1&token=abc'):
            with self.subTest(u=u),self.assertRaises(PostingError):validate_page(u)
    def test_body_and_attachment(self):
        html='<title>테스트운용 글로벌매크로팀 인턴 채용</title><table><tr><th>내용</th><td>담당업무<br>'+('기업 분석 및 운용 업무 지원. '*12)+'<a href="/files/application.hwp">입사지원서.hwp</a><script>secret</script><form>personal input</form></td></tr></table>'
        out=extract_page(html,'https://www.kofia.or.kr/brd/m_96/view.do?seq=123','글로벌매크로팀 인턴 채용','테스트운용','kofia')
        self.assertIn('담당업무',out['text'])
        self.assertNotIn('secret',out['text'])
        self.assertNotIn('personal input',out['text'])
        self.assertEqual(out['attachments'][0]['url'],'https://www.kofia.or.kr/files/application.hwp')
    def test_wrong_title(self):
        with self.assertRaises(PostingError):extract_page('<title>영업팀 채용</title><div class="entry-content">'+('본문 '*100)+'</div>','https://www.trustonasset.com/?p=1','부동산투자 인턴 채용','테스트','truston')
    def test_no_whole_page_fallback(self):
        with self.assertRaises(PostingError):extract_page('<title>부동산투자 인턴 채용</title><body>'+('메뉴 '*100)+'</body>','https://www.trustonasset.com/?p=1','부동산투자 인턴 채용','테스트','truston')
