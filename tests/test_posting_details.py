import unittest
from search_collect import convert, merge, deduplicate, build_prompt
from test_search_collect import BASE, TODAY, NOW, OFF

FILE='https://example.com/files/application.hwp'
APPLY='https://example.com/apply/123'
DETAIL={'detail_source':OFF,'detail_read':True,'duties':'업무 지원','qualifications':'신입 가능','apply_url':APPLY,'files':[{'name':'입사지원서.hwp','url':FILE}]}

class PostingDetailsTests(unittest.TestCase):
    def cv(self, **changes):
        return convert(BASE|DETAIL|changes,{OFF,FILE,APPLY},TODAY,NOW)
    def test_details(self):
        j=self.cv()
        self.assertEqual(j['posting_details']['duties'],'업무 지원')
        self.assertEqual(j['posting_details']['source'],OFF)
        self.assertEqual(j['attachments'][0]['url'],FILE)
        self.assertEqual(j['apply_url'],APPLY)
    def test_missing_source(self):
        self.assertNotIn('posting_details',self.cv(detail_source='https://example.org/no'))
        self.assertNotIn('posting_details',self.cv(detail_read=False))
    def test_unconfirmed_file(self):
        j=self.cv(files=[{'name':'지원서','url':'https://example.org/unknown'}],apply_url='https://example.org/no')
        self.assertIsNone(j['attachments'][0]['url'])
        self.assertIsNone(j['apply_url'])
    def test_private_link(self):
        bad='https://example.com/files/a?token=private'
        j=convert(BASE|DETAIL|{'files':[{'name':'지원서','url':bad}]},{OFF,bad},TODAY,NOW)
        self.assertIsNone(j['attachments'][0]['url'])
    def test_preserve_when_unread(self):
        j=self.cv()
        jobs,_=merge({'jobs':[j]},{'jobs':[BASE]},{OFF},TODAY,NOW)
        self.assertEqual(jobs[0]['posting_details'],j['posting_details'])
        self.assertEqual(jobs[0]['attachments'],j['attachments'])
        self.assertEqual(jobs[0]['apply_url'],APPLY)
    def test_timestamp_only_not_changed(self):
        j=self.cv()
        jobs,c=merge({'jobs':[j]},{'jobs':[BASE|DETAIL]},{OFF,FILE,APPLY},TODAY,'2026-11-30T10:00:00+09:00')
        self.assertEqual(c['changed'],0)
    def test_prompt_retains_limit(self):
        p=build_prompt(TODAY)
        self.assertIn('최대 40개',p)
        self.assertIn('detail_source',p)

if __name__=='__main__': unittest.main()
