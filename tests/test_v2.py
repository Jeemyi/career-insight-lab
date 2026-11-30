import unittest,io,zipfile
from extract import classify,essay,extract
from crawler import detail_body,attachment_rows,compact_date
from research import response_parts
class SelectionTests(unittest.TestCase):
    def test_career_title_new_body(self):self.assertEqual(classify('운용지원 경력직 채용',[('본문','신입도 지원 가능')])[0],'eligible')
    def test_experience_required(self):self.assertEqual(classify('경력직 채용',[('본문','관련 경력 3년 이상 필수')])[0],'excluded')
    def test_priority_not_required(self):self.assertEqual(classify('신입사원 채용',[('본문','관련 경력 2년 이상 우대')])[0],'eligible')
    def test_mixed(self):self.assertEqual(classify('신입 채용',[('본문','관련 경력 3년 이상 필수')])[0],'review')
    def test_unread_attachment(self):self.assertEqual(classify('인턴 채용',[],True)[0],'review')
    def test_unknown(self):self.assertEqual(classify('운용지원 채용',[])[0],'review')
    def test_attachment_eligibility(self):self.assertEqual(classify('직원 모집',[('양식.docx','경력 무관')])[0],'eligible')
    def test_essay_fixed(self):
        x=essay([('지원서.docx','자기소개서\n1. 지원동기 (500자)\n2. 입사 후 포부 (1,000byte)')]);self.assertEqual(x['type'],'fixed');self.assertEqual(x['questions'][1]['limit'],1000)
    def test_essay_free(self):self.assertEqual(essay([('본문','자기소개서 자유양식')])['type'],'free')
    def test_missing_not_free(self):self.assertEqual(essay([('본문','이력서 제출')])['type'],'review')
    def test_external(self):self.assertEqual(essay([('본문','자기소개서 자유양식')],external=True)['type'],'review')
    def test_docx(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:z.writestr('word/document.xml','<w:document xmlns:w="x"><w:p><w:r><w:t>자기소개서</w:t></w:r></w:p><w:p><w:r><w:t>1. 지원동기 (500자)</w:t></w:r></w:p></w:document>')
        self.assertEqual(essay([('파일',extract('x.docx',b.getvalue()))])['type'],'fixed')
    def test_body(self):
        h='<table><tr><th>회원사명</th><td>회사</td><th>접수기간</th><td>20261130~20261203</td></tr><tr><th>첨부1</th><td><a href="javascript:test()">x.hwp</a></td></tr><tr><th>내용</th></tr><tr><td>신입 지원 가능</td></tr></table>'
        self.assertEqual(detail_body(h),'신입 지원 가능');self.assertIsNone(attachment_rows(h,'https://www.kofia.or.kr/a')[0]['url']);self.assertEqual(compact_date('20261130~20261203','2026-11-30'),'2026-12-03')
    def test_research_no_citations(self):
        with self.assertRaises(RuntimeError):response_parts({'status':'completed','output':[]})
    def test_research_response(self):
        t,l=response_parts({'status':'completed','output':[{'type':'web_search_call','status':'completed'},{'type':'message','content':[{'type':'output_text','text':'test','annotations':[{'type':'url_citation','url':'https://example.org','title':'source'}]}]}]});self.assertEqual(t,'test');self.assertIn('https://example.org',l)
if __name__=='__main__':unittest.main()
