import unittest
from datetime import date
from search_collect import convert, merge, url, deduplicate, same_job, posting_link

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
    def test_cross_source_same_role(self):
        a=self.cv(); b=self.cv(source_url=OTHER, official_url='', role='운용지원')
        b['first_seen']='2026-11-30T10:00:00+09:00'
        jobs=deduplicate([b,a]); self.assertEqual(len(jobs),1)
        self.assertEqual(jobs[0]['id'],a['id']); self.assertIn(b['id'],jobs[0]['alias_ids'])
        self.assertEqual(jobs[0]['first_seen'],a['first_seen'])
        self.assertIn(OTHER,jobs[0]['alternate_urls'])
    def test_conjunction_role(self):
        a=self.cv(role='주식운용 및 리서치'); b=self.cv(role='주식운용·리서치',source_url=OTHER,official_url='')
        self.assertEqual(len(deduplicate([a,b])),1)
    def test_different_openings_not_merged(self):
        a=self.cv(role='운용지원'); b=self.cv(role='리서치'); c=self.cv(listed_date='2026-11-29'); d=self.cv(deadline='2026-12-07')
        for x in (b,c,d): self.assertFalse(same_job(a,x))
    def test_same_post_url_parameters(self):
        self.assertEqual(posting_link('https://www.trustonasset.com/?cat=61&p=55519&rpage=1'),posting_link('https://trustonasset.com/?p=55519'))
        self.assertEqual(posting_link('https://www.kofia.or.kr/brd/m_96/view.do?seq=123'),posting_link('https://m.kofia.or.kr/brd/m_33/view.do?seq=123&page=1'))
        self.assertFalse(posting_link('https://financial-junction.com/jobs'))
    def test_reviewed_equivalent_role(self):
        a=self.cv(company='케이와이프라이빗에쿼티',role='PEF 운용팀 기업분석·가치평가')
        b=self.cv(company='케이와이프라이빗에쿼티',role='PEF 투자대상 분석·가치평가',source_url=OTHER,official_url='')
        self.assertEqual(len(deduplicate([a,b])),1)
        self.assertFalse(same_job(a,self.cv(company='케이와이프라이빗에쿼티',role='PEF 운용지원')))
    def test_merge_cross_source_does_not_create_new(self):
        a=self.cv(); row=BASE|{'source_url':OTHER,'official_url':''}
        jobs,c=merge({'jobs':[a]},{'jobs':[row]},{OTHER},TODAY,NOW)
        self.assertEqual(len(jobs),1); self.assertEqual(c['new'],0); self.assertEqual(jobs[0]['id'],a['id'])
        self.assertEqual(deduplicate(jobs),jobs)

    def test_title_company_prefix_and_date_range(self):
        a=self.cv(company='우리자산신탁',title='채용연계형 인턴 모집',role='')
        b=self.cv(company='우리자산신탁',title='[우리자산신탁] 채용연계형 인턴 모집 (12/4~12/13)',role='채용연계형 인턴',source_url=OTHER,official_url='')
        self.assertTrue(same_job(a,b))
        rows=deduplicate([a,b])
        self.assertEqual(len(rows),1)
        self.assertIn(next(j['id'] for j in (a,b) if j['id']!=rows[0]['id']),rows[0]['alias_ids'])
    def test_title_and_role_suffixes(self):
        a=self.cv(company='코리아에셋투자증권',title='내부회계관리팀 인턴사원 모집',role='내부회계관리팀')
        b=self.cv(company='코리아에셋투자증권',title='[코리아에셋투자증권] 내부회계관리팀 인턴사원 모집',role='내부회계관리팀 인턴사원',source_url=OTHER,official_url='')
        self.assertTrue(same_job(a,b))
    def test_distinct_roles_in_group(self):
        a=self.cv(title='각 부문별 신입 채용',role='해외영업')
        b=self.cv(title='각 부문별 신입 채용',role='기관영업')
        self.assertFalse(same_job(a,b))
        self.assertFalse(same_job(a,self.cv(title='각 부문별 신입 채용',role='')))
    def test_recruitment_location_distinction(self):
        a=self.cv(title='[주식리서치] 동계 체험형 인턴 채용',role='주식리서치')
        b=self.cv(title='[주식리서치(전주사무소)] 동계 체험형 인턴 채용',role='주식리서치(전주사무소)',source_url=OTHER,official_url='')
        self.assertFalse(same_job(a,b))

if __name__=='__main__': unittest.main()
