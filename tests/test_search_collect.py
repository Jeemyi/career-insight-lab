import unittest
from datetime import date
from search_collect import convert, merge, url

TODAY=date(2026,11,30); NOW='2026-11-30T09:00:00+09:00'
OFF='https://example.com/post/123'; OTHER='https://example.org/jobs'
BASE={'company':'A','title':'신입 채용','role':'운용지원','listed_date':'2026-11-30','deadline':'2026-12-06','deadline_kind':'date','eligibility':'entry','evidence':'신입 모집','source_url':OFF,'official_url':OFF,'official_read':True,'restrictions':'','restrictions_unknown':False,'student_only':False,'early_close':False,'essay_type':'unknown'}
class SearchTests(unittest.TestCase):
    def cv(self, **changes): return convert(BASE|changes,{OFF,OTHER},TODAY,NOW)
    def test_eligible(self): self.assertEqual(self.cv()['status'],'eligible')
    def test_uncited(self): self.assertIsNone(self.cv(source_url='https://example.net/a'))
    def test_uncited_official(self): self.assertEqual(self.cv(official_url='https://example.net/a')['status'],'review')
    def test_external(self): self.assertEqual(self.cv(source_url=OTHER)['status'],'review')
    def test_student(self): self.assertEqual(self.cv(student_only=True)['status'],'review')
    def test_early(self): self.assertEqual(self.cv(early_close=True)['status'],'review')
    def test_deadline(self): self.assertIsNone(self.cv(deadline='2026-11-29'))
    def test_unknown(self): self.assertEqual(self.cv(deadline='')['status'],'review')
    def test_experienced(self): self.assertIsNone(self.cv(eligibility='experienced_only'))
    def test_stable(self):
        j=self.cv(); jobs,c=merge({'jobs':[j]},{'jobs':[BASE]}, {OFF},TODAY,NOW)
        self.assertEqual(len(jobs),1); self.assertEqual(c['new'],0); self.assertEqual(jobs[0]['id'],j['id'])
    def test_preserve(self):
        j=self.cv(); jobs,c=merge({'jobs':[j]},{'jobs':[]},{OFF},TODAY,NOW); self.assertEqual(jobs,[j])
    def test_multiple_roles(self):
        jobs,c=merge({'jobs':[]},{'jobs':[BASE,BASE|{'role':'리서치'}]},{OFF},TODAY,NOW); self.assertEqual(len(jobs),2)
    def test_essay_not_collected(self): self.assertNotIn('essay',self.cv(essay_type='free',essay_evidence='legacy'))
    def test_legacy_essay_does_not_change_metadata(self):
        j=self.cv(); j['essay']={'type':'free','questions':[]}; j['signature']='legacy'
        jobs,c=merge({'jobs':[j]},{'jobs':[BASE]},{OFF},TODAY,NOW)
        self.assertEqual(c['new'],0); self.assertEqual(c['changed'],0)
        self.assertEqual(jobs[0]['id'],j['id']); self.assertEqual(jobs[0]['first_seen'],j['first_seen'])
    def test_tracking(self): self.assertEqual(url(OFF+'?utm_source=a'),OFF)
if __name__=='__main__': unittest.main()
